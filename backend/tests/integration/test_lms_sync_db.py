"""LMS sync against the compose database, with a scripted LMS (no network).

The real lms-sync container keeps running. The test parks it (next_attempt_at far in the future,
so its unforced runs are "not due"), drives forced runs itself, and restores the sync state and
removes everything it created afterwards.
"""

import time
import uuid

import pytest

pytestmark = pytest.mark.db
psycopg = pytest.importorskip("psycopg")


@pytest.fixture()
def conn():
    from app.core.config import get_settings
    from app.db import get_engine

    try:
        psycopg.connect(get_settings().psycopg_dsn, connect_timeout=3).close()
    except psycopg.OperationalError as exc:
        pytest.skip(f"database not reachable: {exc}")
    with get_engine().connect() as c:
        yield c


@pytest.fixture()
def parked(conn):
    """Saved sync state; the background service is paused for the test and resumed after."""
    from sqlalchemy import text

    saved = dict(conn.execute(text("SELECT * FROM integration.sync_state WHERE source = 'lms'")).mappings().one())
    conn.execute(text("UPDATE integration.sync_state SET next_attempt_at = now() + interval '1 day', "
                      "cursor = NULL, consecutive_failures = 0 WHERE source = 'lms'"))
    conn.commit()
    tag = f"test-{uuid.uuid4().hex[:8]}"
    yield tag
    conn.rollback()
    conn.execute(text("DELETE FROM core.student_activity WHERE source = 'lms' AND external_id LIKE :t"),
                 {"t": f"{tag}%"})
    conn.execute(text("DELETE FROM integration.inbound_rejects WHERE source = 'lms' AND external_id LIKE :t"),
                 {"t": f"{tag}%"})
    conn.execute(text("DELETE FROM integration.events WHERE idempotency_key LIKE :k"), {"k": f"LMS-PULL-{tag}%"})
    conn.execute(text("DELETE FROM integration.events WHERE idempotency_key = 'LMS-PULL-start' "
                      "AND request_id LIKE :t"), {"t": f"{tag}%"})
    conn.execute(text("""
        UPDATE integration.sync_state SET cursor = :cursor, last_attempt_at = :last_attempt_at,
            last_success_at = :last_success_at, last_error = :last_error,
            consecutive_failures = :consecutive_failures, next_attempt_at = now(),
            events_received = :events_received, events_rejected = :events_rejected
        WHERE source = 'lms'"""), saved)
    conn.commit()


def _roster_pair(conn):
    from sqlalchemy import text

    return conn.execute(text("""
        SELECT st.student_number, e.section_id FROM core.enrollments e
        JOIN core.students st ON st.student_id = e.student_id LIMIT 1""")).one()


def _scripted(*pages):
    """Each item: (status, body) or (status, None) for a failure."""
    from app.integration.lms_client import LmsResponse

    queue = list(pages)
    calls = []

    def fetch(cursor, limit, request_id):
        calls.append(cursor)
        status, body = queue.pop(0)
        return LmsResponse(status, body, None if status == 200 else "scripted failure",
                           2.0 if status == 429 else None)
    fetch.calls = calls
    return fetch


def _sync(conn, fetch, tag):
    from app.core.config import get_settings
    from app.integration.lms_sync import sync_once

    for _ in range(50):  # the service may be mid-run when the test starts
        result = sync_once(conn, fetch, get_settings(), force=True, request_id=f"{tag}-req")
        if result.status != "busy":
            return result
        time.sleep(0.2)
    raise AssertionError("sync lock never became free")


def _event(tag, n, number, section, **kw):
    e = {"id": f"{tag}-{n}", "type": "LMS_LOGIN", "outcome": "SUCCESS", "duration_minutes": 3,
         "occurred_at": "2026-10-28T09:00:00Z", "user": {"sis_user_id": number},
         "section": {"sis_section_id": str(section)}}
    e.update(kw)
    return e


def test_pages_are_stored_once_and_the_cursor_advances(conn, parked):
    from sqlalchemy import text

    tag = parked
    number, section = _roster_pair(conn)
    page1 = [_event(tag, i, number, section) for i in range(3)] + [_event(tag, "bad", "STU-NOPE", section)]
    page2 = [page1[2], _event(tag, 3, number, section)]       # at-least-once: repeats the last event
    fetch = _scripted((200, {"events": page1, "next_cursor": f"{tag}-c4", "has_more": True}),
                      (200, {"events": page2, "next_cursor": f"{tag}-c5", "has_more": False}))

    r = _sync(conn, fetch, tag)
    assert (r.status, r.pages, r.received, r.inserted, r.duplicates, r.rejected) == ("ok", 2, 6, 4, 1, 1)
    assert fetch.calls == [None, f"{tag}-c4"]
    rows = conn.execute(text("SELECT activity_id, student_id, section_id FROM core.student_activity "
                             "WHERE external_id LIKE :t"), {"t": f"{tag}%"}).all()
    assert len(rows) == 4 and all(a >= 1_000_000_000 and s == section for a, _, s in rows)
    state = conn.execute(text("SELECT cursor, consecutive_failures FROM integration.sync_state "
                              "WHERE source = 'lms'")).one()
    assert tuple(state) == (f"{tag}-c5", 0)
    reject = conn.execute(text("SELECT reason FROM integration.inbound_rejects WHERE external_id = :e"),
                          {"e": f"{tag}-bad"}).scalar_one()
    assert reject == "unknown student 'STU-NOPE'"


def test_failures_back_off_and_recover_without_losing_the_cursor(conn, parked):
    from sqlalchemy import text

    tag = parked
    number, section = _roster_pair(conn)
    conn.execute(text("UPDATE integration.sync_state SET cursor = :c WHERE source = 'lms'"), {"c": f"{tag}-c0"})
    conn.commit()
    fetch = _scripted((503, None), (429, None), (401, None),
                      (200, {"events": [_event(tag, 1, number, section)], "next_cursor": f"{tag}-c1",
                             "has_more": False}))

    assert _sync(conn, fetch, tag).status == "retrying"
    assert _sync(conn, fetch, tag).status == "retrying"
    assert _sync(conn, fetch, tag).status == "failed"            # 401: not retryable, waits the maximum
    state = conn.execute(text("SELECT cursor, consecutive_failures, next_attempt_at > now() + interval '200 seconds' "
                              "FROM integration.sync_state WHERE source = 'lms'")).one()
    assert tuple(state) == (f"{tag}-c0", 3, True)

    r = _sync(conn, fetch, tag)
    assert (r.status, r.inserted, r.cursor) == ("ok", 1, f"{tag}-c1")
    attempts = conn.execute(text("SELECT attempt_number, result, http_status FROM integration.events "
                                 "WHERE idempotency_key = :k ORDER BY attempt_number"),
                            {"k": f"LMS-PULL-{tag}-c0"}).all()
    assert [tuple(a) for a in attempts] == [(1, "RETRYING", 503), (2, "RETRYING", 429), (3, "FAILURE", 401),
                                            (4, "SUCCESS", 200)]


def test_a_failed_store_keeps_nothing_from_the_page(conn, parked, monkeypatch):
    from sqlalchemy import text

    from app.integration import lms_sync

    tag = parked
    number, section = _roster_pair(conn)
    original = lms_sync.store_page

    def crash(c, page):
        original(c, page)
        raise RuntimeError("simulated crash after the insert")

    monkeypatch.setattr(lms_sync, "store_page", crash)
    fetch = _scripted((200, {"events": [_event(tag, 1, number, section)], "next_cursor": f"{tag}-c1",
                             "has_more": False}))
    with pytest.raises(RuntimeError):
        _sync(conn, fetch, tag)
    assert conn.execute(text("SELECT count(*) FROM core.student_activity WHERE external_id LIKE :t"),
                        {"t": f"{tag}%"}).scalar_one() == 0
    assert conn.execute(text("SELECT cursor FROM integration.sync_state WHERE source = 'lms'")).scalar_one() is None
