"""Mock Learning Management System (LMS): the external system the app pulls student activity from.

Standard library only, like the mock SIS: a small, separate, independently deployable service.

The LMS keeps its own copy of the roster (read once from the workbook at start-up, as an LMS would
get it from the SIS) and records new activity events for students enrolled in Active-term sections
while it runs. Its API is a typical cursor-paginated event feed:

    GET /api/v1/activity?after=<cursor>&limit=<n>      (Bearer token)
    -> {"events": [...], "next_cursor": "...", "has_more": true|false}

Events identify people and sections the way LMSs do, by SIS identifiers (sis_user_id = student
number, sis_section_id = SIS section id), so the consumer has to map them back.

Realistic awkward parts, all configurable and changeable at runtime through /admin/failure-mode:
  * injected failures (500, 502, 503, 504) and rate limiting (429 with Retry-After)
  * at-least-once delivery: a page sometimes repeats the last event of the previous page
  * a small share of bad events (unknown student, unknown section, unknown activity type)
POST /admin/burst {"count": n} adds n events at once, to show paging through a backlog.
"""

import contextlib
import hmac
import json
import os
import random
import re
import sqlite3
import sys
import threading
import uuid
import zipfile
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from xml.etree import ElementTree

TOKEN = os.environ.get("LMS_API_TOKEN", "")
DB_PATH = os.environ.get("LMS_DB_PATH", "/data/lms.db")
WORKBOOK = os.environ.get("LMS_ROSTER_WORKBOOK", "/roster/University_Student_Synthetic_Dataset.xlsx")
PORT = int(os.environ.get("LMS_PORT", "9100"))
EVENT_INTERVAL_S = float(os.environ.get("LMS_EVENT_INTERVAL_S", "10"))
EVENTS_PER_TICK = int(os.environ.get("LMS_EVENTS_PER_TICK", "5"))
MAX_PAGE = 500
FAILURE_STATUSES = (500, 502, 503, 504)
ACTIVITY_WEIGHTS = {"LMS_LOGIN": 30, "CONTENT_VIEW": 30, "ASSIGNMENT_SUBMIT": 15, "QUIZ_ATTEMPT": 15,
                    "CLASS_ATTENDANCE": 10}

_state_lock = threading.Lock()
_state = {
    "failure_rate": float(os.environ.get("LMS_FAILURE_RATE", "0.05")),
    "rate_limit_rate": float(os.environ.get("LMS_RATE_LIMIT_RATE", "0.03")),
    "duplicate_rate": float(os.environ.get("LMS_DUPLICATE_RATE", "0.1")),
    "bad_event_rate": float(os.environ.get("LMS_BAD_EVENT_RATE", "0.02")),
    "generating": True,
}
_db_lock = threading.Lock()
_db: sqlite3.Connection
_roster: list[tuple[str, int]] = []   # (student_number, section_id) for active enrollments


def log(event: str, **fields: object) -> None:
    record = {"timestamp": datetime.now(UTC).isoformat(), "service": "mock-lms", "event": event, **fields}
    print(json.dumps(record, default=str), flush=True)


# ---------------------------------------------------------------- roster (minimal .xlsx reader)

_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
       "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
       "rel": "http://schemas.openxmlformats.org/package/2006/relationships"}


def read_sheets(path: str, names: set[str]) -> dict[str, list[dict[str, str]]]:
    """Rows of the named sheets as dicts of header -> cell text. Enough for ids and statuses."""
    with zipfile.ZipFile(path) as z:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ElementTree.fromstring(z.read("xl/sharedStrings.xml"))
            shared = ["".join(t.text or "" for t in si.iter(f"{{{_NS['m']}}}t")) for si in root.findall("m:si", _NS)]
        rels = {r.get("Id"): r.get("Target") for r in
                ElementTree.fromstring(z.read("xl/_rels/workbook.xml.rels")).findall("rel:Relationship", _NS)}
        out: dict[str, list[dict[str, str]]] = {}
        sheets = ElementTree.fromstring(z.read("xl/workbook.xml")).find("m:sheets", _NS)
        for sheet in list(sheets) if sheets is not None else []:
            name = sheet.get("name", "")
            if name not in names:
                continue
            target = rels[sheet.get(f"{{{_NS['r']}}}id")].lstrip("/")
            target = target if target.startswith("xl/") else f"xl/{target}"
            rows: list[list[str]] = []
            for row in ElementTree.fromstring(z.read(target)).iter(f"{{{_NS['m']}}}row"):
                cells: dict[int, str] = {}
                for c in row.findall("m:c", _NS):
                    col = _column_index(c.get("r", "A1"))
                    if c.get("t") == "inlineStr":
                        cells[col] = "".join(t.text or "" for t in c.iter(f"{{{_NS['m']}}}t"))
                        continue
                    v = c.find("m:v", _NS)
                    text = v.text if v is not None and v.text is not None else ""
                    cells[col] = shared[int(text)] if c.get("t") == "s" and text else text
                rows.append([cells.get(i, "") for i in range(max(cells, default=-1) + 1)])
            header = rows[0] if rows else []
            out[name] = [dict(zip(header, r, strict=False)) for r in rows[1:]]
        return out


def _column_index(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref)
    n = 0
    for ch in letters.group(0) if letters else "A":
        n = n * 26 + ord(ch) - 64
    return n - 1


def _int(text: str) -> int | None:
    try:
        return int(float(text))
    except ValueError:
        return None


def load_roster(path: str) -> list[tuple[str, int]]:
    sheets = read_sheets(path, {"Terms", "Students", "Course_Sections", "Enrollments"})
    active_terms = {_int(t["term_id"]) for t in sheets["Terms"] if t.get("status") == "Active"}
    sections = {_int(s["section_id"]) for s in sheets["Course_Sections"] if _int(s["term_id"]) in active_terms}
    numbers = {_int(s["student_id"]): s["student_number"] for s in sheets["Students"]}
    roster = {(numbers[_int(e["student_id"])], sid) for e in sheets["Enrollments"]
              if e.get("enrollment_status") == "Enrolled" and (sid := _int(e["section_id"])) in sections
              and _int(e["student_id"]) in numbers}
    return sorted((n, s) for n, s in roster if s is not None)


# ---------------------------------------------------------------- event store

def init_db() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("""CREATE TABLE IF NOT EXISTS events (
        seq      INTEGER PRIMARY KEY AUTOINCREMENT,
        event_id TEXT NOT NULL UNIQUE,
        body     TEXT NOT NULL)""")
    conn.commit()
    return conn


def make_event(rng: random.Random) -> dict:
    student, section = rng.choice(_roster)
    kind = rng.choices(list(ACTIVITY_WEIGHTS), weights=list(ACTIVITY_WEIGHTS.values()))[0]
    outcome = ("ABSENT" if rng.random() < 0.2 else "SUCCESS") if kind == "CLASS_ATTENDANCE" \
        else ("FAILURE" if rng.random() < 0.15 else "SUCCESS")
    with _state_lock:
        bad = rng.random() < _state["bad_event_rate"]
    if bad:  # the kinds of bad data a real feed carries
        flaw = rng.choice(("user", "section", "type"))
        student = "STU-999999" if flaw == "user" else student
        section = 999_999 if flaw == "section" else section
        kind = "PEER_REVIEW" if flaw == "type" else kind
    return {
        "id": f"lms-evt-{uuid.uuid4().hex[:16]}",
        "type": kind,
        "outcome": outcome,
        "duration_minutes": 0 if outcome == "ABSENT" else rng.randint(1, 120),
        "occurred_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "user": {"sis_user_id": student},
        "section": {"sis_section_id": str(section)},
    }


def add_events(n: int, rng: random.Random) -> int:
    if not _roster or n <= 0:
        return 0
    events = [make_event(rng) for _ in range(n)]
    with _db_lock:
        _db.executemany("INSERT INTO events (event_id, body) VALUES (?, ?)",
                        [(e["id"], json.dumps(e)) for e in events])
        _db.commit()
    return n


def generator(stop: threading.Event) -> None:
    rng = random.Random()
    while not stop.wait(EVENT_INTERVAL_S):
        with _state_lock:
            on = _state["generating"]
        if on:
            add_events(rng.randint(1, EVENTS_PER_TICK), rng)


def _cursor(seq: int) -> str:
    return f"c{seq}"


def _seq(cursor: str | None) -> int | None:
    if not cursor:
        return 0
    m = re.fullmatch(r"c(\d{1,18})", cursor)
    return int(m.group(1)) if m else None


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "MockLMS/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, *args: object) -> None:
        pass

    def _send(self, status: int, body: dict | None = None, headers: dict | None = None, **log_fields: object) -> None:
        data = json.dumps(body or {}).encode()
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
            delivered = False
        log("lms.response", method=self.command, path=urlparse(self.path).path, status=status,
            delivered=delivered, request_id=self.headers.get("X-Request-ID"), **log_fields)

    def _authorized(self) -> bool:
        return bool(TOKEN) and hmac.compare_digest(self.headers.get("Authorization", ""), f"Bearer {TOKEN}")

    def _body(self) -> dict | None:
        length = int(self.headers.get("Content-Length") or 0)
        if length > 64 * 1024:
            self._send(413, {"error": "payload too large"})
            return None
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            body = None
        if not isinstance(body, dict):
            self._send(400, {"error": "body must be a JSON object"})
            return None
        return body

    def do_GET(self) -> None:
        url = urlparse(self.path)
        if url.path == "/health":
            return self._send(200, {"status": "ok", "roster_size": len(_roster)})
        if not self._authorized():
            return self._send(401, {"error": "missing or invalid bearer token"})
        if url.path == "/admin/failure-mode":
            with _state_lock:
                return self._send(200, dict(_state))
        if url.path == "/api/v1/activity":
            return self._activity(parse_qs(url.query))
        self._send(404, {"error": "not found"})

    def do_POST(self) -> None:
        if not self._authorized():
            return self._send(401, {"error": "missing or invalid bearer token"})
        body = self._body()
        if body is None:
            return
        if self.path == "/admin/failure-mode":
            return self._set_failure_mode(body)
        if self.path == "/admin/burst":
            count = body.get("count", 500)
            if not isinstance(count, int) or not 1 <= count <= 50_000:
                return self._send(422, {"error": "count must be an integer between 1 and 50000"})
            return self._send(200, {"added": add_events(count, random.Random())})
        self._send(404, {"error": "not found"})

    def _set_failure_mode(self, body: dict) -> None:
        updates: dict[str, float | bool] = {}
        for key in ("failure_rate", "rate_limit_rate", "duplicate_rate", "bad_event_rate"):
            if key in body:
                value = body[key]
                if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 <= value <= 1:
                    return self._send(422, {"error": f"{key} must be a number between 0 and 1"})
                updates[key] = float(value)
        if "generating" in body:
            if not isinstance(body["generating"], bool):
                return self._send(422, {"error": "generating must be true or false"})
            updates["generating"] = body["generating"]
        with _state_lock:
            _state.update(updates)
            current = dict(_state)
        log("lms.failure_mode_changed", **current)
        self._send(200, current)

    def _activity(self, query: dict[str, list[str]]) -> None:
        after = _seq(query.get("after", [""])[0])
        if after is None:
            return self._send(400, {"error": "invalid cursor"})
        try:
            limit = int(query.get("limit", ["100"])[0])
        except ValueError:
            limit = -1
        if not 1 <= limit <= MAX_PAGE:
            return self._send(400, {"error": f"limit must be between 1 and {MAX_PAGE}"})

        with _state_lock:
            failure_rate, rate_limit_rate, duplicate_rate = (
                _state["failure_rate"], _state["rate_limit_rate"], _state["duplicate_rate"])
        roll = random.random()
        if roll < rate_limit_rate:
            return self._send(429, {"error": "rate limit exceeded"}, {"Retry-After": "5"}, cursor=_cursor(after))
        if roll < rate_limit_rate + failure_rate:
            status = random.choice(FAILURE_STATUSES)
            return self._send(status, {"error": f"injected failure ({status})"}, cursor=_cursor(after))

        start = after - 1 if after > 0 and random.random() < duplicate_rate else after  # at-least-once
        with _db_lock:
            rows = _db.execute("SELECT seq, body FROM events WHERE seq > ? ORDER BY seq LIMIT ?",
                               (start, limit + 1)).fetchall()
        page, more = rows[:limit], len(rows) > limit
        events = [json.loads(body) for _, body in page]
        next_seq = max([after, *(seq for seq, _ in page)])
        self._send(200, {"events": events, "next_cursor": _cursor(next_seq), "has_more": more},
                   cursor=_cursor(after), returned=len(events), has_more=more)


def main() -> int:
    global _db, _roster
    if not TOKEN:
        print("LMS_API_TOKEN must be set", file=sys.stderr)
        return 1
    _roster = load_roster(WORKBOOK)
    if not _roster:
        log("lms.no_roster", workbook=WORKBOOK)
    _db = init_db()
    stop = threading.Event()
    threading.Thread(target=generator, args=(stop,), daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server.daemon_threads = True
    log("lms.started", port=PORT, roster_size=len(_roster), event_interval_s=EVENT_INTERVAL_S, **_state)
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()
    stop.set()
    return 0


if __name__ == "__main__":
    sys.exit(main())
