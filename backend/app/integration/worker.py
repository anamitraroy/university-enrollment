"""Outbox worker: delivers queued publications to the SIS with retries.

    python -m app.integration.worker

Concurrency and crash safety
  * Rows are claimed with FOR UPDATE SKIP LOCKED, so several workers never take the same row.
  * A claim is a lease (locked_until). If a worker dies mid-delivery, the lease expires and the
    row is claimed again. The SIS may then see the same request twice; the Idempotency-Key
    makes that harmless.
Every attempt is written to integration.events in the dataset's Integration_Events shape.
"""

import json
import signal
import sys
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import Connection, text

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging, get_logger
from app.integration.policy import backoff_seconds, classify
from app.integration.sis_client import SisResponse, post_capacity_plan

log = get_logger("worker")

Sender = Callable[[dict, str, str | None], SisResponse]   # (payload, idempotency_key, request_id)


def claim_batch(conn: Connection, batch_size: int, lease_s: int) -> list[dict[str, Any]]:
    rows = conn.execute(text("""
        UPDATE integration.outbox o
        SET status = 'in_flight', locked_until = now() + make_interval(secs => :lease), updated_at = now()
        WHERE o.outbox_id IN (
            SELECT outbox_id FROM integration.outbox
            WHERE (status = 'pending' AND next_attempt_at <= now())
               OR (status = 'in_flight' AND locked_until < now())
            ORDER BY next_attempt_at, outbox_id
            LIMIT :n
            FOR UPDATE SKIP LOCKED)
        RETURNING o.outbox_id, o.target_system, o.event_type, o.idempotency_key, o.payload, o.attempts,
                  o.max_attempts, o.request_id"""), {"lease": lease_s, "n": batch_size}).mappings().all()
    conn.commit()
    return [dict(r) for r in rows]


def deliver(conn: Connection, row: dict[str, Any], send: Sender, settings: Settings) -> str:
    """Make one delivery attempt for a claimed row and record it. Returns the new outbox status."""
    attempt = int(row["attempts"]) + 1
    payload = row["payload"] if isinstance(row["payload"], dict) else json.loads(row["payload"])
    structlog.contextvars.bind_contextvars(outbox_id=row["outbox_id"], request_id=row["request_id"],
                                           idempotency_key=row["idempotency_key"], attempt=attempt)
    requested_at = datetime.now(UTC)
    started = time.perf_counter()
    resp = send(payload, row["idempotency_key"], row["request_id"])
    duration_ms = round((time.perf_counter() - started) * 1000, 1)
    outcome = classify(resp.status, resp.error)

    if outcome.decision == "success":
        status, result, delay = "delivered", "SUCCESS", 0.0
    elif outcome.decision == "retry" and attempt < int(row["max_attempts"]):
        status, result = "pending", "RETRYING"
        delay = backoff_seconds(attempt, settings.outbox_backoff_base_s, settings.outbox_backoff_cap_s,
                                resp.retry_after)
    else:
        status, result, delay = "failed", "FAILURE", 0.0

    reference = (resp.body or {}).get("sis_reference") if outcome.decision == "success" else None
    error = None if outcome.decision == "success" else outcome.reason

    conn.execute(text("""
        INSERT INTO integration.events (source, target_system, event_type, idempotency_key, attempt_number,
                                        result, http_status, requested_at, completed_at, error_message,
                                        request_id, outbox_id)
        VALUES ('app', :target, :event, :key, :attempt, :result, :http, :req_at, :done_at, :err, :rid, :oid)"""),
        {"target": row["target_system"], "event": row["event_type"], "key": row["idempotency_key"],
         "attempt": attempt, "result": result, "http": resp.status, "req_at": requested_at,
         "done_at": datetime.now(UTC) if result == "SUCCESS" else None, "err": error,
         "rid": row["request_id"], "oid": row["outbox_id"]})
    conn.execute(text("""
        UPDATE integration.outbox
        SET attempts = :attempt, status = :status, locked_until = NULL, updated_at = now(),
            next_attempt_at = now() + make_interval(secs => :delay),
            last_error = :err,
            delivered_at = CASE WHEN :status = 'delivered' THEN now() ELSE delivered_at END,
            external_reference = COALESCE(:ref, external_reference)
        WHERE outbox_id = :oid"""),
        {"attempt": attempt, "status": status, "delay": delay, "err": error, "ref": reference,
         "oid": row["outbox_id"]})
    conn.commit()

    level = log.info if status != "failed" else log.error
    level("outbox.attempt", result=result, http_status=resp.status, duration_ms=duration_ms,
          next_status=status, retry_in_s=delay if status == "pending" else None, replayed=resp.replayed,
          sis_reference=reference, error=error)
    structlog.contextvars.unbind_contextvars("outbox_id", "request_id", "idempotency_key", "attempt")
    return status


def run(stop: threading.Event, settings: Settings) -> None:
    from app.db import get_engine

    engine = get_engine()

    def send(payload: dict, key: str, request_id: str | None) -> SisResponse:
        return post_capacity_plan(settings.sis_base_url, settings.sis_api_token, payload, key, request_id,
                                  settings.sis_timeout_s)

    log.info("worker.started", sis=settings.sis_base_url, batch=settings.worker_batch_size)
    while not stop.is_set():
        try:
            with engine.connect() as conn:
                rows = claim_batch(conn, settings.worker_batch_size, settings.outbox_lease_s)
                for row in rows:
                    deliver(conn, row, send, settings)
        except Exception:
            # Keep the loop alive (e.g. the database restarting); claimed rows are re-leased later.
            log.exception("worker.loop_error")
            rows = []
        if not rows:
            stop.wait(settings.worker_poll_interval_s)
    log.info("worker.stopped")


def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    if not settings.sis_api_token:
        log.error("worker.misconfigured", reason="SIS_API_TOKEN is not set")
        return 1
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    run(stop, settings)
    return 0


if __name__ == "__main__":
    sys.exit(main())
