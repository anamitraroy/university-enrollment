"""Outbox and worker against the compose database, with a scripted SIS (no network).

Rows are created already leased (in_flight, lease far in the future) so the real worker container
running alongside never picks them up; the test drives `deliver` itself.
"""

import json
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


def _leased_row(conn, max_attempts=3):
    from sqlalchemy import text

    key = f"test-{uuid.uuid4().hex}"
    row = conn.execute(text("""
        INSERT INTO integration.outbox (target_system, event_type, aggregate_type, aggregate_id, idempotency_key,
                                        payload, status, locked_until, max_attempts, request_id)
        VALUES ('SIS', 'CAPACITY_PLAN_SYNC', 'test', 'test', :key, CAST(:payload AS jsonb), 'in_flight',
                now() + interval '1 hour', :max, 'test-request')
        RETURNING outbox_id, target_system, event_type, idempotency_key, payload, attempts, max_attempts,
                  request_id"""), {"key": key, "payload": json.dumps({"term_id": 6, "courses": []}),
                                   "max": max_attempts}).mappings().first()
    conn.commit()
    return dict(row)


def _status(conn, outbox_id):
    from sqlalchemy import text

    return conn.execute(text("SELECT status, attempts, external_reference, last_error FROM integration.outbox "
                             "WHERE outbox_id = :id"), {"id": outbox_id}).mappings().first()


def _scripted(*responses):
    from app.integration.sis_client import SisResponse

    queue = list(responses)

    def send(payload, key, request_id):
        status, body = queue.pop(0)
        return SisResponse(status, body, None if status and status < 300 else "scripted", None)
    return send


@pytest.fixture()
def settings():
    from app.core.config import Settings

    return Settings(_env_file=None, outbox_backoff_base_s=0.01, outbox_backoff_cap_s=0.02)


def test_retry_then_success_records_every_attempt(conn, settings):
    from app.integration.outbox import list_events
    from app.integration.worker import deliver

    row = _leased_row(conn)
    send = _scripted((503, {}), (None, None), (201, {"sis_reference": "SIS-CP-TEST"}))
    assert deliver(conn, row, send, settings) == "pending"
    for attempts in (1, 2):
        row = {**row, "attempts": attempts}
        status = deliver(conn, row, send, settings)
    assert status == "delivered"
    final = _status(conn, row["outbox_id"])
    assert final["attempts"] == 3 and final["external_reference"] == "SIS-CP-TEST"
    results = [e["result"] for e in list_events(conn, "app", row["outbox_id"], 10)][::-1]
    assert results == ["RETRYING", "RETRYING", "SUCCESS"]


def test_attempts_exhausted_marks_failed(conn, settings):
    from app.integration.worker import deliver

    row = _leased_row(conn, max_attempts=2)
    send = _scripted((500, {}), (500, {}))
    deliver(conn, row, send, settings)
    assert deliver(conn, {**row, "attempts": 1}, send, settings) == "failed"


def test_conflict_is_not_retried(conn, settings):
    from app.integration.worker import deliver

    row = _leased_row(conn, max_attempts=5)
    assert deliver(conn, row, _scripted((409, {})), settings) == "failed"
    assert _status(conn, row["outbox_id"])["attempts"] == 1


def test_publish_is_idempotent_per_forecast(conn):
    from fastapi.testclient import TestClient

    from app.main import create_app

    client = TestClient(create_app())
    run_id = client.post("/api/v1/forecasts", json={}).json()["forecast_run_id"]
    first = client.post(f"/api/v1/forecasts/{run_id}/publish")
    second = client.post(f"/api/v1/forecasts/{run_id}/publish")
    assert first.status_code == 202 and second.status_code == 200
    assert first.json()["outbox_id"] == second.json()["outbox_id"]
    assert client.get(f"/api/v1/forecasts/{run_id}/publication").json()["outbox_id"] == first.json()["outbox_id"]
