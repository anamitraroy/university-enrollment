"""Operational state of the system, read from the database.

Shared by the Ops page (/api/v1/ops/...) and the Prometheus metrics (/metrics), so the numbers an
operator sees and the numbers alerts fire on are the same numbers.
"""

import json
from typing import Any

from sqlalchemy import Connection, text

from app.core.errors import NotFoundError
from app.etl.quality import RULES
from app.integration.lms_sync import status as lms_status

VALIDATION_RULES = {
    "INVALID_TYPE": "Value could not be parsed as the expected type; row rejected.",
    "REQUIRED_MISSING": "Required value missing; row rejected.",
    "VALUE_NOT_ALLOWED": "Value is not one of the allowed values; row rejected.",
    "OUT_OF_RANGE": "Number outside the allowed range; row rejected.",
    "DUPLICATE_KEY": "Duplicate primary or unique key; every copy rejected.",
    "FK_ORPHAN": "References a row that does not exist or was rejected; row rejected.",
    "TERM_SEASON_UNKNOWN": "Term name does not start with a season; row rejected.",
}
RULE_DESCRIPTIONS = {**VALIDATION_RULES, **{r.code: r.description for r in RULES}}

_LATEST_BATCH = """(SELECT load_batch_id FROM etl.load_batch WHERE status = 'succeeded'
                    ORDER BY finished_at DESC LIMIT 1)"""


def _json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


_BATCH_COLS = """load_batch_id, source_file, scope, left(file_sha256, 12) AS file_sha256_prefix, status,
               started_at, finished_at, extract(epoch FROM finished_at - started_at)::float AS duration_s,
               stats, error"""


def _batch_row(r: Any) -> dict[str, Any]:
    d = dict(r)
    tables = (_json(d.pop("stats")) or {}).get("tables", {})
    d["rows_read"] = sum(t.get("read", 0) for t in tables.values())
    d["rows_rejected"] = sum(t.get("rejected", 0) for t in tables.values())
    d["rows_inserted"] = sum(t.get("inserted", 0) for t in tables.values())
    d["rows_updated"] = sum(t.get("updated", 0) for t in tables.values())
    return d


def load_history(conn: Connection, limit: int = 10) -> list[dict[str, Any]]:
    rows = conn.execute(text(f"SELECT {_BATCH_COLS} FROM etl.load_batch ORDER BY load_batch_id DESC LIMIT :limit"),
                        {"limit": limit}).mappings().all()
    return [_batch_row(r) for r in rows]


def load_detail(conn: Connection, batch_id: int) -> dict[str, Any]:
    """One load: what it read, wrote and rejected per table, and its findings per rule."""
    from app.etl.sources import LABELS

    row = conn.execute(text(f"SELECT {_BATCH_COLS} FROM etl.load_batch WHERE load_batch_id = :b"),
                       {"b": batch_id}).mappings().first()
    if row is None:
        raise NotFoundError("load batch", batch_id)
    stats = (_json(row["stats"]) or {}).get("tables", {})
    keys = ("read", "accepted", "rejected", "inserted", "updated", "unchanged", "missing_from_source")
    tables = [{"table": name, "label": LABELS.get(name, name), **{k: t.get(k) for k in keys}}
              for name, t in stats.items()]
    rules = conn.execute(text("""
        SELECT rule_code, action, severity, entity, count(*)::int AS findings,
               count(*) FILTER (WHERE details ? 'from_load_batch')::int AS carried_over
        FROM etl.dq_issue WHERE load_batch_id = :b
        GROUP BY 1, 2, 3, 4
        ORDER BY array_position(ARRAY['rejected', 'corrected', 'flagged'], action), severity = 'info',
                 findings DESC, rule_code"""),
                         {"b": batch_id}).mappings().all()
    return {"batch": _batch_row(row), "tables": tables,
            "rules": [{**dict(r), "description": RULE_DESCRIPTIONS.get(r["rule_code"], "")} for r in rules]}


def load_findings(conn: Connection, batch_id: int, action: str | None, rule_code: str | None,
                  limit: int) -> list[dict[str, Any]]:
    """Findings of one load, with the file row (number and values) behind each rejection."""
    from app.quality_export import file_rows

    if conn.execute(text("SELECT 1 FROM etl.load_batch WHERE load_batch_id = :b"), {"b": batch_id}).first() is None:
        raise NotFoundError("load batch", batch_id)
    rows = [dict(r) for r in conn.execute(text("""
        SELECT dq_issue_id, load_batch_id, rule_code, entity, entity_id, action, message, details FROM etl.dq_issue
        WHERE load_batch_id = :b AND (CAST(:a AS text) IS NULL OR action = :a)
          AND (CAST(:r AS text) IS NULL OR rule_code = :r)
        ORDER BY array_position(ARRAY['rejected', 'corrected', 'flagged'], action), rule_code,
                 entity_id NULLS LAST, dq_issue_id
        LIMIT :n"""), {"b": batch_id, "a": action, "r": rule_code, "n": limit}).mappings().all()]
    in_file = file_rows(conn, rows)
    out = []
    for n, r in enumerate(rows):
        details = _json(r.pop("details")) or {}
        row_num, values = in_file.get(n, (None, None))
        out.append({**r, "details": {k: v for k, v in details.items() if k not in ("row", "from_load_batch")},
                    "file_row": row_num if row_num is not None else details.get("row"),
                    "file_values": values, "from_load_batch": details.get("from_load_batch")})
    return out


def data_quality_summary(conn: Connection) -> list[dict[str, Any]]:
    rows = conn.execute(text(f"""
        SELECT rule_code, action, severity, entity, count(*)::int AS findings
        FROM etl.dq_issue WHERE load_batch_id = {_LATEST_BATCH}
        GROUP BY 1, 2, 3, 4 ORDER BY severity = 'info', findings DESC, rule_code""")).mappings().all()
    return [{**dict(r), "description": RULE_DESCRIPTIONS.get(r["rule_code"], "")} for r in rows]


def data_quality_samples(conn: Connection, rule_code: str, limit: int) -> list[dict[str, Any]]:
    rows = conn.execute(text(f"""
        SELECT dq_issue_id, entity, entity_id, action, message, details
        FROM etl.dq_issue WHERE load_batch_id = {_LATEST_BATCH} AND rule_code = :rule
        ORDER BY entity_id NULLS LAST, dq_issue_id LIMIT :limit"""),
                        {"rule": rule_code, "limit": limit}).mappings().all()
    return [{**dict(r), "details": _json(r["details"])} for r in rows]


def snapshot(conn: Connection) -> dict[str, Any]:
    """Everything the Ops page headline and the metrics need, in one round of small queries."""
    loads = load_history(conn, 1)
    last_ok = conn.execute(text(
        "SELECT load_batch_id, finished_at, extract(epoch FROM finished_at)::float AS ts FROM etl.load_batch "
        "WHERE status = 'succeeded' ORDER BY finished_at DESC LIMIT 1")).mappings().first()

    outbox = {r["status"]: r["n"] for r in conn.execute(text(
        "SELECT status, count(*)::int AS n FROM integration.outbox GROUP BY 1")).mappings().all()}
    oldest = conn.execute(text(
        "SELECT extract(epoch FROM now() - min(created_at))::float FROM integration.outbox "
        "WHERE status IN ('pending', 'in_flight')")).scalar_one()

    attempts = {r["result"]: r["n"] for r in conn.execute(text(
        "SELECT result, count(*)::int AS n FROM integration.events WHERE source = 'app' AND target_system = 'SIS' "
        "GROUP BY 1")).mappings().all()}
    attempts_24h = {r["result"]: r["n"] for r in conn.execute(text(
        "SELECT result, count(*)::int AS n FROM integration.events WHERE source = 'app' AND target_system = 'SIS' "
        "AND requested_at > now() - interval '24 hours' GROUP BY 1")).mappings().all()}

    forecast = conn.execute(text("""
        SELECT r.forecast_run_id, r.model_name, r.created_at, extract(epoch FROM r.finished_at)::float AS ts,
               t.term_name AS target_term_name, r.backtest
        FROM analytics.forecast_run r JOIN core.terms t ON t.term_id = r.target_term_id
        WHERE r.status = 'succeeded' ORDER BY r.forecast_run_id DESC LIMIT 1""")).mappings().first()
    forecast_out = None
    if forecast:
        backtest = _json(forecast["backtest"]) or {}
        cands = {c["model"]: c for c in backtest.get("candidates", [])}
        forecast_out = {
            "forecast_run_id": forecast["forecast_run_id"], "model_name": forecast["model_name"],
            "created_at": forecast["created_at"], "finished_ts": forecast["ts"],
            "target_term_name": forecast["target_term_name"],
            "wape": cands.get(forecast["model_name"], {}).get("wape"),
            "baseline_wape": cands.get(backtest.get("baseline", ""), {}).get("wape"),
            "interval_coverage": (backtest.get("interval") or {}).get("backtest_coverage"),
        }

    auth = conn.execute(text("""
        SELECT (SELECT count(*) FROM auth.sessions s JOIN auth.users u ON u.user_id = s.user_id
                WHERE s.revoked_at IS NULL AND s.expires_at > now() AND u.is_active)::int AS active_sessions,
               (SELECT count(*) FROM auth.audit_log WHERE action = 'login.failed'
                AND at > now() - interval '24 hours')::int AS failed_logins_24h,
               (SELECT count(*) FROM auth.users WHERE locked_until > now())::int AS locked_accounts,
               (SELECT count(*) FROM auth.users WHERE is_active)::int AS active_users,
               (SELECT count(*) FROM auth.api_keys k JOIN auth.users u ON u.user_id = k.user_id
                WHERE k.revoked_at IS NULL AND k.expires_at > now() AND u.is_active)::int AS active_api_keys"""
    )).mappings().first()

    ingest = {r["status"]: r["n"] for r in conn.execute(text(
        "SELECT status, count(*)::int AS n FROM etl.ingestions WHERE received_at > now() - interval '24 hours' "
        "GROUP BY 1")).mappings().all()}
    oldest_ingest = conn.execute(text(
        "SELECT extract(epoch FROM now() - min(received_at))::float FROM etl.ingestions "
        "WHERE status IN ('queued', 'loading')")).scalar_one()
    ai = conn.execute(text("""
        SELECT count(*) FILTER (WHERE status = 'answered')::int AS answered,
               count(*) FILTER (WHERE status = 'failed')::int AS failed,
               COALESCE(sum(COALESCE(prompt_tokens, 0) + COALESCE(completion_tokens, 0)), 0)::int AS tokens
        FROM ai.interactions WHERE created_at > now() - interval '24 hours'""")).mappings().one()

    dq = data_quality_summary(conn)
    return {
        "etl": {
            "last_batch": loads[0] if loads else None,
            "last_success_batch_id": last_ok["load_batch_id"] if last_ok else None,
            "last_success_at": last_ok["finished_at"] if last_ok else None,
            "last_success_ts": last_ok["ts"] if last_ok else None,
        },
        "data_quality": {
            "rejected": sum(r["findings"] for r in dq if r["action"] == "rejected"),
            "flagged": sum(r["findings"] for r in dq if r["action"] == "flagged"),
            "for_review": sum(r["findings"] for r in dq if r["severity"] == "info"),   # part of flagged
            "corrected": sum(r["findings"] for r in dq if r["action"] == "corrected"),
            "rules": dq,
        },
        "outbox": {
            "by_status": {s: outbox.get(s, 0) for s in ("pending", "in_flight", "delivered", "failed")},
            "oldest_undelivered_age_s": oldest,
        },
        "integration": {"attempts": attempts, "attempts_24h": attempts_24h},
        "forecast": forecast_out,
        "auth": dict(auth) if auth else {},
        "lms": lms_status(conn, recent_rejects=0),
        "ingest": {
            "by_status_24h": {s: ingest.get(s, 0)
                              for s in ("queued", "loading", "succeeded", "failed", "invalid", "duplicate")},
            "oldest_waiting_age_s": oldest_ingest,
        },
        "assistant": {"answered_24h": ai["answered"], "failed_24h": ai["failed"], "tokens_24h": ai["tokens"]},
    }
