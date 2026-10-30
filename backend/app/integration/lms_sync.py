"""Inbound sync: pull new student activity from the LMS into core.student_activity.

    python -m app.integration.lms_sync           # one run (make lms-sync)
    python -m app.integration.lms_sync --loop    # the lms-sync service

How it stays correct
  * Cursor-based: integration.sync_state holds the LMS cursor. Each page is stored and the cursor
    advanced in ONE transaction, so a crash between the two can't skip or double-count a page.
  * Idempotent: rows are keyed by (source, external_id). The LMS delivers at least once (a page may
    repeat an event); a repeat inserts nothing and is counted as a duplicate.
  * Mapped and validated: the LMS identifies students by student number and sections by SIS
    section id. Events that don't map, or carry unknown values, go to integration.inbound_rejects
    with the reason; the rest of the page is still stored.
  * Failures back off: the same retry classification as the SIS worker (429/5xx/timeouts retry,
    other 4xx don't), exponential backoff with jitter, honoring Retry-After. Each page fetch that
    returns data or fails is recorded in integration.events, so it shows on the Integrations page.
  * One run at a time: a Postgres advisory lock, so the service and a manual "Sync now" can't overlap.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import signal
import sys
import threading
import uuid
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import Connection, text

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging, get_logger
from app.integration.lms_client import LmsResponse, get_activity
from app.integration.policy import backoff_seconds, classify

log = get_logger("lms_sync")

SOURCE = "lms"
TARGET_SYSTEM = "LMS"
EVENT_TYPE = "ACTIVITY_PULL"
LOCK_KEY = 7_340_002     # pg advisory lock key (the ETL uses 7_340_001)
ACTIVITY_TYPES = frozenset({"LMS_LOGIN", "CONTENT_VIEW", "ASSIGNMENT_SUBMIT", "QUIZ_ATTEMPT", "CLASS_ATTENDANCE"})
RESULTS = frozenset({"SUCCESS", "FAILURE", "ABSENT"})

Fetcher = Callable[[str | None, int, str], LmsResponse]   # (cursor, limit, request_id)


@dataclass
class SyncResult:
    status: Literal["ok", "not_due", "busy", "retrying", "failed"]
    pages: int = 0
    received: int = 0
    inserted: int = 0
    duplicates: int = 0
    rejected: int = 0
    cursor: str | None = None
    has_more: bool = False
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ParsedPage:
    rows: list[dict[str, Any]] = field(default_factory=list)
    rejects: list[dict[str, Any]] = field(default_factory=list)


# ---------------------------------------------------------------- mapping and validation (pure)

def _external_id(event: dict[str, Any]) -> str:
    value = event.get("id")
    if isinstance(value, str) and 0 < len(value) <= 200:
        return value
    digest = hashlib.sha256(json.dumps(event, sort_keys=True, default=str).encode()).hexdigest()
    return f"no-id-{digest[:24]}"


def _nested(event: dict[str, Any], outer: str, inner: str) -> Any:
    value = event.get(outer)
    return value.get(inner) if isinstance(value, dict) else None


def _timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        ts = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return ts if ts.tzinfo else ts.replace(tzinfo=UTC)


def lookup_keys(events: Iterable[dict[str, Any]]) -> tuple[set[str], set[int]]:
    """The student numbers and section ids a page refers to, for one lookup query each."""
    numbers: set[str] = set()
    sections: set[int] = set()
    for e in events:
        if isinstance(n := _nested(e, "user", "sis_user_id"), str):
            numbers.add(n)
        with contextlib.suppress(TypeError, ValueError):
            sections.add(int(_nested(e, "section", "sis_section_id")))
    return numbers, sections


def parse_page(events: list[Any], students: dict[str, int], sections: set[int]) -> ParsedPage:
    """Map LMS events to core.student_activity rows; anything that can't be stored becomes a reject."""
    page = ParsedPage()
    for event in events:
        if not isinstance(event, dict):
            page.rejects.append({"external_id": _external_id({"value": event}), "reason": "event is not an object",
                                 "payload": {"value": event}})
            continue
        ext = _external_id(event)
        number = _nested(event, "user", "sis_user_id")
        raw_section = _nested(event, "section", "sis_section_id")
        try:
            section_id: int | None = int(raw_section)
        except (TypeError, ValueError):
            section_id = None
        duration = event.get("duration_minutes")
        at = _timestamp(event.get("occurred_at"))

        if not isinstance(event.get("id"), str):
            reason = "missing event id"
        elif number not in students:
            reason = f"unknown student {number!r}"
        elif section_id is None or section_id not in sections:
            reason = f"unknown section {raw_section!r}"
        elif event.get("type") not in ACTIVITY_TYPES:
            reason = f"unknown activity type {event.get('type')!r}"
        elif event.get("outcome") not in RESULTS:
            reason = f"unknown outcome {event.get('outcome')!r}"
        elif not isinstance(duration, int) or isinstance(duration, bool) or duration < 0:
            reason = f"invalid duration_minutes {duration!r}"
        elif at is None:
            reason = f"invalid occurred_at {event.get('occurred_at')!r}"
        else:
            page.rows.append({"external_id": ext, "student_id": students[number], "section_id": section_id,
                              "event_at": at, "activity_type": event["type"], "result": event["outcome"],
                              "duration_minutes": duration})
            continue
        page.rejects.append({"external_id": ext, "reason": reason, "payload": event})
    return page


# ---------------------------------------------------------------- database steps

def _resolve(conn: Connection, events: list[Any]) -> tuple[dict[str, int], set[int]]:
    numbers, section_ids = lookup_keys(e for e in events if isinstance(e, dict))
    students: dict[str, int] = {}
    sections: set[int] = set()
    if numbers:
        students = {r.student_number: int(r.student_id) for r in conn.execute(text(
            "SELECT student_id, student_number FROM core.students WHERE student_number = ANY(CAST(:n AS text[]))"),
            {"n": sorted(numbers)})}
    if section_ids:
        sections = {int(r.section_id) for r in conn.execute(text(
            "SELECT section_id FROM core.sections WHERE section_id = ANY(CAST(:s AS integer[]))"),
            {"s": sorted(section_ids)})}
    return students, sections


def store_page(conn: Connection, page: ParsedPage) -> tuple[int, int]:
    """Insert accepted rows and rejects (no commit). Returns (inserted, rejected), new rows only."""
    inserted = rejected = 0
    if page.rows:
        cols = ("external_id", "student_id", "section_id", "event_at", "activity_type", "result", "duration_minutes")
        params = {c: [r[c] for r in page.rows] for c in cols}
        inserted = len(conn.execute(text("""
            INSERT INTO core.student_activity (activity_id, source, external_id, student_id, section_id, event_at,
                                               activity_type, result, duration_minutes, received_at)
            SELECT nextval('core.lms_activity_id_seq'), 'lms', e.external_id, e.student_id, e.section_id,
                   e.event_at, e.activity_type, e.result, e.duration_minutes, now()
            FROM unnest(CAST(:external_id AS text[]), CAST(:student_id AS integer[]),
                        CAST(:section_id AS integer[]), CAST(:event_at AS timestamptz[]),
                        CAST(:activity_type AS text[]), CAST(:result AS text[]),
                        CAST(:duration_minutes AS integer[]))
                 AS e(external_id, student_id, section_id, event_at, activity_type, result, duration_minutes)
            ON CONFLICT (source, external_id) WHERE external_id IS NOT NULL DO NOTHING
            RETURNING 1"""), params).all())
    if page.rejects:
        rejected = len(conn.execute(text("""
            INSERT INTO integration.inbound_rejects (source, external_id, reason, payload)
            SELECT 'lms', r.external_id, r.reason, r.payload
            FROM unnest(CAST(:ext AS text[]), CAST(:reason AS text[]), CAST(:payload AS jsonb[]))
                 AS r(external_id, reason, payload)
            ON CONFLICT (source, external_id) DO NOTHING
            RETURNING 1"""),
            {"ext": [r["external_id"] for r in page.rejects], "reason": [r["reason"] for r in page.rejects],
             "payload": [json.dumps(r["payload"], default=str) for r in page.rejects]}).all())
    return inserted, rejected


def _record_attempt(conn: Connection, cursor: str | None, result: str, http_status: int | None,
                    requested_at: datetime, error: str | None, request_id: str) -> None:
    key = f"LMS-PULL-{cursor or 'start'}"
    conn.execute(text("""
        INSERT INTO integration.events (source, target_system, event_type, idempotency_key, attempt_number, result,
                                        http_status, requested_at, completed_at, error_message, request_id)
        SELECT 'app', :target, :event, :key,
               1 + (SELECT count(*) FROM integration.events WHERE idempotency_key = :key), :result,
               :http, :req_at, CASE WHEN :result = 'SUCCESS' THEN now() END, :err, :rid"""),
        {"target": TARGET_SYSTEM, "event": EVENT_TYPE, "key": key, "result": result, "http": http_status,
         "req_at": requested_at, "err": error, "rid": request_id})


def _try_lock(conn: Connection) -> bool:
    got = bool(conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK_KEY}).scalar_one())
    conn.commit()
    return got


def _unlock(conn: Connection) -> None:
    conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_KEY})
    conn.commit()


# ---------------------------------------------------------------- one run

def sync_once(conn: Connection, fetch: Fetcher, settings: Settings, *, force: bool = False,
              max_pages: int | None = None, request_id: str | None = None) -> SyncResult:
    """Fetch and store pages until caught up, a page fails, or max_pages is reached."""
    if not _try_lock(conn):
        return SyncResult("busy", error="another sync is running")
    try:
        return _run(conn, fetch, settings, force, max_pages or settings.lms_max_pages_per_run,
                    request_id or uuid.uuid4().hex)
    finally:
        conn.rollback()  # a failed statement leaves the transaction aborted; unlocking needs a clean one
        _unlock(conn)


def _run(conn: Connection, fetch: Fetcher, settings: Settings, force: bool, max_pages: int,
         request_id: str) -> SyncResult:
    state = conn.execute(text("SELECT cursor, consecutive_failures, next_attempt_at <= now() AS due "
                              "FROM integration.sync_state WHERE source = :s"), {"s": SOURCE}).mappings().one()
    conn.commit()
    result = SyncResult("ok", cursor=state["cursor"])
    if not force and not state["due"]:
        result.status = "not_due"
        return result

    failures = int(state["consecutive_failures"])
    for _ in range(max_pages):
        cursor = result.cursor
        requested_at = datetime.now(UTC)
        resp = fetch(cursor, settings.lms_page_size, request_id)
        body = resp.body or {}
        outcome = classify(resp.status, resp.error)
        malformed = outcome.decision == "success" and (
            not isinstance(body.get("events"), list) or not isinstance(body.get("next_cursor"), str))
        if outcome.decision != "success" or malformed:
            failures += 1
            retry = outcome.decision == "retry"
            reason = "malformed page (events or next_cursor missing)" if malformed else outcome.reason
            delay = backoff_seconds(failures, settings.lms_backoff_base_s, settings.lms_backoff_cap_s,
                                    resp.retry_after) if retry else settings.lms_backoff_cap_s
            _record_attempt(conn, cursor, "RETRYING" if retry else "FAILURE", resp.status, requested_at, reason,
                            request_id)
            conn.execute(text("""
                UPDATE integration.sync_state
                SET last_attempt_at = now(), last_error = :err, consecutive_failures = :f,
                    next_attempt_at = now() + make_interval(secs => :delay)
                WHERE source = :s"""), {"err": reason, "f": failures, "delay": delay, "s": SOURCE})
            conn.commit()
            log.warning("lms_sync.page_failed", cursor=cursor, http_status=resp.status, error=reason,
                        consecutive_failures=failures, retry_in_s=delay)
            result.status, result.error = ("retrying" if retry else "failed"), reason
            return result

        events: list[Any] = body["events"]
        students, sections = _resolve(conn, events)
        page = parse_page(events, students, sections)
        inserted, rejected = store_page(conn, page)
        has_more = bool(body.get("has_more")) and body["next_cursor"] != cursor
        if events:
            _record_attempt(conn, cursor, "SUCCESS", resp.status, requested_at, None, request_id)
        conn.execute(text("""
            UPDATE integration.sync_state
            SET cursor = :cursor, last_attempt_at = now(), last_success_at = now(), last_error = NULL,
                consecutive_failures = 0, events_received = events_received + :ins,
                events_rejected = events_rejected + :rej,
                next_attempt_at = now() + make_interval(secs => :delay)
            WHERE source = :s"""),
            {"cursor": body["next_cursor"], "ins": inserted, "rej": rejected, "s": SOURCE,
             "delay": 0 if has_more else settings.lms_sync_interval_s})
        conn.commit()   # page rows, rejects, attempt record and cursor: all or nothing

        failures = 0
        result.pages += 1
        result.received += len(events)
        result.inserted += inserted
        result.rejected += rejected
        result.duplicates += len(page.rows) - inserted
        result.cursor, result.has_more = body["next_cursor"], has_more
        if not has_more:
            break
    if result.received:
        log.info("lms_sync.run", **{k: v for k, v in result.as_dict().items() if k != "status"})
    return result


# ---------------------------------------------------------------- status for the API and metrics

def list_rejects(conn: Connection, limit: int, offset: int = 0) -> list[dict[str, Any]]:
    rows = conn.execute(text("""
        SELECT reject_id, external_id, reason, received_at FROM integration.inbound_rejects
        WHERE source = :s ORDER BY received_at DESC, reject_id DESC LIMIT :n OFFSET :o"""),
                        {"s": SOURCE, "n": limit, "o": offset}).mappings().all()
    return [dict(r) for r in rows]


def status(conn: Connection, recent_rejects: int = 10) -> dict[str, Any]:
    state = conn.execute(text("""
        SELECT cursor, last_attempt_at, last_success_at, last_error, consecutive_failures, next_attempt_at,
               events_received, events_rejected,
               extract(epoch FROM now() - last_success_at)::float AS last_success_age_s,
               extract(epoch FROM last_success_at)::float AS last_success_ts
        FROM integration.sync_state WHERE source = :s"""), {"s": SOURCE}).mappings().one()
    counts = conn.execute(text("""
        SELECT count(*) FILTER (WHERE received_at > now() - interval '24 hours')::int AS received_24h,
               count(*)::int AS stored_total
        FROM core.student_activity WHERE source = 'lms'""")).mappings().one()
    rejects_24h = int(conn.execute(text(
        "SELECT count(*) FROM integration.inbound_rejects WHERE source = :s "
        "AND received_at > now() - interval '24 hours'"), {"s": SOURCE}).scalar_one())
    rejects = conn.execute(text("""
        SELECT reject_id, external_id, reason, received_at FROM integration.inbound_rejects
        WHERE source = :s ORDER BY received_at DESC, reject_id DESC LIMIT :n"""),
        {"s": SOURCE, "n": recent_rejects}).mappings().all()
    return {**dict(state), **dict(counts), "rejected_24h": rejects_24h,
            "recent_rejects": [dict(r) for r in rejects]}


# ---------------------------------------------------------------- entry points

def make_fetcher(settings: Settings) -> Fetcher:
    def fetch(cursor: str | None, limit: int, request_id: str) -> LmsResponse:
        return get_activity(settings.lms_base_url, settings.lms_api_token, cursor, limit, request_id,
                            settings.lms_timeout_s)
    return fetch


def loop(stop: threading.Event, settings: Settings, poll_s: float = 5.0) -> None:
    from app.db import get_engine

    engine, fetch = get_engine(), make_fetcher(settings)
    log.info("lms_sync.started", lms=settings.lms_base_url, interval_s=settings.lms_sync_interval_s)
    while not stop.is_set():
        try:
            with engine.connect() as conn:
                result = sync_once(conn, fetch, settings)
        except Exception:
            log.exception("lms_sync.loop_error")  # e.g. the database restarting; the next run retries
            result = SyncResult("failed")
        stop.wait(0.2 if result.has_more else poll_s)
    log.info("lms_sync.stopped")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pull student activity from the LMS")
    parser.add_argument("--loop", action="store_true", help="keep running (the lms-sync service)")
    args = parser.parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    if not settings.lms_api_token:
        log.error("lms_sync.misconfigured", reason="LMS_API_TOKEN is not set")
        return 1
    if args.loop:
        stop = threading.Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: stop.set())
        loop(stop, settings)
        return 0

    from app.db import get_engine

    with get_engine().connect() as conn:
        result = sync_once(conn, make_fetcher(settings), settings, force=True)
    print(json.dumps(result.as_dict()))
    return 0 if result.status in ("ok", "not_due") else 1


if __name__ == "__main__":
    sys.exit(main())

