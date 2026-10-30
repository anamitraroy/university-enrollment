"""Transactional outbox for publishing to external systems.

Publishing never calls the external system inside the user's request. It writes an outbox row
(committed with the request); the worker delivers it later, with retries. So a slow or failing
SIS can never make the app slow or lose a publication, and every attempt is on record.
"""

import json
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text

from app.api import repository as repo
from app.core.errors import NotFoundError

TARGET_SIS = "SIS"
EVENT_CAPACITY_PLAN = "CAPACITY_PLAN_SYNC"
AGGREGATE_FORECAST = "forecast_run"

OUTBOX_COLS = """outbox_id, target_system, event_type, aggregate_type, aggregate_id, idempotency_key, status,
                 attempts, max_attempts, next_attempt_at, last_error, external_reference, request_id,
                 created_at, updated_at, delivered_at"""


class PublishError(ValueError):
    """The request cannot be published (e.g. the forecast run did not succeed)."""


class OutboxStateError(ValueError):
    """The outbox row is not in a state that allows the requested change."""


def idempotency_key_for_run(run_id: int) -> str:
    """Deterministic: publishing the same forecast twice is one delivery, here and at the SIS."""
    return f"sis-capacity-plan-run-{run_id}"


def build_capacity_plan(run: dict[str, Any]) -> dict[str, Any]:
    created = run["created_at"]
    return {
        "forecast_run_id": run["forecast_run_id"],
        "term_id": run["target_term_id"],
        "term_name": run["target_term_name"],
        "model": run["model_name"],
        "generated_at": created.isoformat() if isinstance(created, datetime) else str(created),
        "courses": [
            {"course_id": c["entity_id"], "code": c["code"], "title": c["name"],
             "department": c["department_name"], "sections_scheduled": c["sections"],
             "seats_scheduled": c["capacity"], "forecast_demand": float(c["predicted"]),
             "forecast_low": float(c["lower_bound"]), "forecast_high": float(c["upper_bound"]),
             "recommended_sections": c["recommended_sections"], "risk_flag": c["risk_flag"]}
            for c in run["courses"]
        ],
    }


def enqueue_forecast_publication(conn: Connection, run_id: int, request_id: str | None,
                                 max_attempts: int) -> tuple[dict[str, Any], bool]:
    """Queue a forecast for delivery to the SIS. Returns (outbox row, created). Idempotent per run."""
    run = repo.get_forecast_run(conn, run_id)
    if run["status"] != "succeeded":
        raise PublishError(f"forecast run {run_id} has status {run['status']}; only succeeded runs can be published")
    key = idempotency_key_for_run(run_id)
    inserted = conn.execute(text("""
        INSERT INTO integration.outbox (target_system, event_type, aggregate_type, aggregate_id,
                                        idempotency_key, payload, request_id, max_attempts)
        VALUES (:target, :event, :agg, :agg_id, :key, CAST(:payload AS jsonb), :rid, :max)
        ON CONFLICT (idempotency_key) DO NOTHING
        RETURNING outbox_id"""),
        {"target": TARGET_SIS, "event": EVENT_CAPACITY_PLAN, "agg": AGGREGATE_FORECAST, "agg_id": str(run_id),
         "key": key, "payload": json.dumps(build_capacity_plan(run)), "rid": request_id, "max": max_attempts}).first()
    conn.commit()
    row = conn.execute(text(f"SELECT {OUTBOX_COLS} FROM integration.outbox WHERE idempotency_key = :key"),
                       {"key": key}).mappings().one()  # inserted above or by an earlier publish
    return dict(row), inserted is not None


def publication_for_run(conn: Connection, run_id: int) -> dict[str, Any] | None:
    row = conn.execute(text(f"SELECT {OUTBOX_COLS} FROM integration.outbox "
                            "WHERE aggregate_type = :agg AND aggregate_id = :id"),
                       {"agg": AGGREGATE_FORECAST, "id": str(run_id)}).mappings().first()
    return dict(row) if row else None


def list_outbox(conn: Connection, limit: int, offset: int = 0) -> list[dict[str, Any]]:
    rows = conn.execute(text(f"SELECT {OUTBOX_COLS} FROM integration.outbox ORDER BY outbox_id DESC "
                             "LIMIT :limit OFFSET :offset"), {"limit": limit, "offset": offset}).mappings().all()
    return [dict(r) for r in rows]


def retry_failed(conn: Connection, outbox_id: int, extra_attempts: int) -> dict[str, Any]:
    """Give a failed delivery another round of attempts. Attempt numbers keep counting up."""
    row = conn.execute(text(f"""
        UPDATE integration.outbox
        SET status = 'pending', next_attempt_at = now(), max_attempts = attempts + :extra, updated_at = now()
        WHERE outbox_id = :id AND status = 'failed'
        RETURNING {OUTBOX_COLS}"""), {"id": outbox_id, "extra": extra_attempts}).mappings().first()
    if row is None:
        exists = conn.execute(text("SELECT status FROM integration.outbox WHERE outbox_id = :id"),
                              {"id": outbox_id}).first()
        conn.rollback()
        if exists is None:
            raise NotFoundError("outbox entry", outbox_id)
        raise OutboxStateError(f"only failed deliveries can be retried (this one is {exists[0]})")
    conn.commit()
    return dict(row)


def list_events(conn: Connection, source: str, outbox_id: int | None, limit: int,
                offset: int = 0) -> list[dict[str, Any]]:
    rows = conn.execute(text("""
        SELECT integration_event_id, source, target_system, event_type, idempotency_key, attempt_number,
               result, http_status, requested_at, completed_at, error_message, request_id, outbox_id
        FROM integration.events
        WHERE (:source = 'all' OR source = :source)
          AND (CAST(:outbox AS bigint) IS NULL OR outbox_id = :outbox)
        ORDER BY requested_at DESC, integration_event_id DESC
        LIMIT :limit OFFSET :offset"""),
        {"source": source, "outbox": outbox_id, "limit": limit, "offset": offset}).mappings().all()
    return [dict(r) for r in rows]


def event_summary(conn: Connection) -> list[dict[str, Any]]:
    """Outcome counts per source and target system: the dataset's history next to this app's deliveries."""
    rows = conn.execute(text("""
        SELECT source, target_system,
               count(*)::int AS total,
               count(*) FILTER (WHERE result = 'SUCCESS')::int  AS success,
               count(*) FILTER (WHERE result = 'RETRYING')::int AS retrying,
               count(*) FILTER (WHERE result = 'FAILURE')::int  AS failure,
               round(avg(attempt_number), 2)::float AS avg_attempt_number
        FROM integration.events
        GROUP BY source, target_system
        ORDER BY source DESC, target_system""")).mappings().all()
    out = []
    for r in rows:
        d = dict(r)
        d["success_rate"] = round(d["success"] / d["total"], 4) if d["total"] else None
        out.append(d)
    return out
