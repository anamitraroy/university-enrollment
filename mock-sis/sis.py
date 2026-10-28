"""Mock Student Information System (SIS): the external system the app publishes capacity plans to.

Standard library only, so it stays a small, separate, independently deployable service.

Behaves like a real-world partner API, including the awkward parts:
  * Bearer-token auth and an Idempotency-Key header on every write
  * Same key + same body  -> the original response is replayed (200, Idempotent-Replayed: true)
  * Same key + other body -> 409 (a client bug the caller must not retry)
  * Injected failures at a configurable rate, using the dataset's status codes
    (429 with Retry-After, 500, 502, 503, 504)
  * Injected "slow success": the plan IS stored but the response arrives after the client's
    timeout, so the client must retry, and only idempotency prevents a duplicate
Failure rates can be changed at runtime through /admin/failure-mode for demos.
"""

import hashlib
import hmac
import json
import os
import random
import re
import sqlite3
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = os.environ.get("SIS_API_TOKEN", "")
DB_PATH = os.environ.get("SIS_DB_PATH", "/data/sis.db")
PORT = int(os.environ.get("SIS_PORT", "9000"))
SLOW_RESPONSE_S = float(os.environ.get("SIS_SLOW_RESPONSE_S", "8"))
MAX_BODY = 2 * 1024 * 1024
FAILURE_STATUSES = (429, 500, 502, 503, 504)

_state_lock = threading.Lock()
_state = {
    "failure_rate": float(os.environ.get("SIS_FAILURE_RATE", "0.05")),
    "timeout_rate": float(os.environ.get("SIS_TIMEOUT_RATE", "0.0")),
}
_db_lock = threading.Lock()
_db: sqlite3.Connection


def log(event: str, **fields) -> None:
    record = {"timestamp": datetime.now(timezone.utc).isoformat(), "service": "mock-sis", "event": event, **fields}
    print(json.dumps(record, default=str), flush=True)


def init_db() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("""CREATE TABLE IF NOT EXISTS capacity_plans (
        idempotency_key TEXT PRIMARY KEY,
        payload_sha256  TEXT NOT NULL,
        sis_reference   TEXT NOT NULL UNIQUE,
        response_json   TEXT NOT NULL,
        received_at     TEXT NOT NULL)""")
    conn.commit()
    return conn


class Handler(BaseHTTPRequestHandler):
    server_version = "MockSIS/1.0"
    protocol_version = "HTTP/1.1"

    # ------------------------------------------------------------ plumbing
    def log_message(self, *args) -> None:  # silence the default access log; we log JSON ourselves
        pass

    def _send(self, status: int, body: dict | None = None, headers: dict | None = None) -> None:
        data = json.dumps(body or {}).encode()
        # One request per connection: early rejections may leave an unread body on the socket,
        # which must never be parsed as a second request.
        self.close_connection = True
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            if rid := self.headers.get("X-Request-ID"):
                self.send_header("X-Request-ID", rid)
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)
            delivered = True
        except (BrokenPipeError, ConnectionResetError):
            delivered = False  # the caller gave up (e.g. timed out) before the response was sent
        log("sis.response", method=self.command, path=self.path, status=status, delivered=delivered,
            request_id=self.headers.get("X-Request-ID"), idempotency_key=self.headers.get("Idempotency-Key"))

    def _authorized(self) -> bool:
        supplied = self.headers.get("Authorization", "")
        return bool(TOKEN) and hmac.compare_digest(supplied, f"Bearer {TOKEN}")

    def _body(self) -> dict | None:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            self._send(413, {"error": "payload too large"})
            return None
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._send(400, {"error": "body is not valid JSON"})
            return None

    # ------------------------------------------------------------ routes
    def do_GET(self) -> None:
        if self.path == "/health":
            return self._send(200, {"status": "ok"})
        if not self._authorized():
            return self._send(401, {"error": "missing or invalid bearer token"})
        if self.path == "/admin/failure-mode":
            with _state_lock:
                return self._send(200, dict(_state))
        if m := re.fullmatch(r"/api/v1/capacity-plans/([\w-]+)", self.path):
            with _db_lock:
                row = _db.execute("SELECT response_json FROM capacity_plans WHERE sis_reference = ?",
                                  (m.group(1),)).fetchone()
            return self._send(200, json.loads(row[0])) if row else self._send(404, {"error": "not found"})
        self._send(404, {"error": "not found"})

    def do_POST(self) -> None:
        if not self._authorized():
            return self._send(401, {"error": "missing or invalid bearer token"})
        if self.path == "/admin/failure-mode":
            return self._set_failure_mode()
        if self.path == "/api/v1/capacity-plans":
            return self._create_plan()
        self._send(404, {"error": "not found"})

    def _set_failure_mode(self) -> None:
        body = self._body()
        if body is None:
            return
        updates = {}
        for key in ("failure_rate", "timeout_rate"):
            if key in body:
                value = body[key]
                if not isinstance(value, (int, float)) or not 0 <= value <= 1:
                    return self._send(422, {"error": f"{key} must be a number between 0 and 1"})
                updates[key] = float(value)
        with _state_lock:
            _state.update(updates)
            current = dict(_state)
        log("sis.failure_mode_changed", **current)
        self._send(200, current)

    def _create_plan(self) -> None:
        key = self.headers.get("Idempotency-Key", "")
        if not re.fullmatch(r"[\w.:-]{8,128}", key):
            return self._send(400, {"error": "Idempotency-Key header is required (8-128 chars)"})
        body = self._body()
        if body is None:
            return
        if not isinstance(body.get("term_id"), int) or not isinstance(body.get("courses"), list):
            return self._send(422, {"error": "term_id (int) and courses (list) are required"})
        digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()

        with _db_lock:
            existing = _db.execute("SELECT payload_sha256, response_json FROM capacity_plans "
                                   "WHERE idempotency_key = ?", (key,)).fetchone()
        if existing:
            if existing[0] != digest:
                return self._send(409, {"error": "Idempotency-Key was already used with a different payload"})
            return self._send(200, json.loads(existing[1]), {"Idempotent-Replayed": "true"})

        with _state_lock:
            failure_rate, timeout_rate = _state["failure_rate"], _state["timeout_rate"]
        roll = random.random()
        if roll < failure_rate:
            status = random.choice(FAILURE_STATUSES)
            headers = {"Retry-After": "2"} if status in (429, 503) else {}
            return self._send(status, {"error": f"injected failure ({status})"}, headers)

        response = {
            "sis_reference": f"SIS-CP-{uuid.uuid4().hex[:10].upper()}",
            "term_id": body["term_id"],
            "accepted_courses": len(body["courses"]),
            "received_at": datetime.now(timezone.utc).isoformat(),
        }
        with _db_lock:
            _db.execute("INSERT INTO capacity_plans VALUES (?, ?, ?, ?, ?)",
                        (key, digest, response["sis_reference"], json.dumps(response), response["received_at"]))
            _db.commit()
        if roll < failure_rate + timeout_rate:
            # Stored, but the caller will have timed out by the time this arrives.
            log("sis.slow_response_injected", idempotency_key=key, delay_s=SLOW_RESPONSE_S)
            time.sleep(SLOW_RESPONSE_S)
        self._send(201, response)


def main() -> int:
    global _db
    if not TOKEN:
        print("SIS_API_TOKEN must be set", file=sys.stderr)
        return 1
    _db = init_db()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server.daemon_threads = True
    log("sis.started", port=PORT, **_state)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
