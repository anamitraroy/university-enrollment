"""Plain-English summaries of a forecast run and of a data load.

The facts are computed here, deterministically, from the database; the model only puts them into words.
That keeps every number in a summary traceable, and the facts are what the tests check.
"""

from __future__ import annotations

import json
import time
from typing import Any

from sqlalchemy import Connection, text

from app import ops
from app.api import repository as repo
from app.assistant.ask import check_budget, record
from app.assistant.llm import Chat, LlmError, make_chat
from app.core.config import Settings
from app.core.errors import NotFoundError
from app.etl.sources import LABELS

SUMMARY_PROMPT = """You write short briefings for university planning staff.
Using ONLY the facts in the JSON the user sends, write {what} in 3 to 5 plain-English sentences
(no bullet points, no headings). Lead with what matters most for planning. Quote the key figures exactly
as given; never add numbers that are not in the facts. Refer to courses by code and title."""


# ---------------------------------------------------------------- facts (pure database reads)

def forecast_facts(conn: Connection, run_id: int) -> dict[str, Any]:
    run = repo.get_forecast_run(conn, run_id)
    if run["status"] != "succeeded":
        raise ValueError(f"forecast run {run_id} has status {run['status']}")
    courses = run["courses"]
    backtest = run.get("backtest") or {}
    cands = {c["model"]: c for c in backtest.get("candidates", [])}
    over = sorted((c for c in courses if c["risk_flag"] == "over_capacity"),
                  key=lambda c: c["upper_bound"] - c["capacity"], reverse=True)
    under = sorted((c for c in courses if c["risk_flag"] == "under_utilized"),
                   key=lambda c: c["predicted"] / max(c["capacity"], 1))
    previous = conn.execute(text("""
        SELECT r.forecast_run_id FROM analytics.forecast_run r
        WHERE r.status = 'succeeded' AND r.target_term_id = :t AND r.forecast_run_id < :id
        ORDER BY r.forecast_run_id DESC LIMIT 1"""), {"t": run["target_term_id"], "id": run_id}).first()
    prev_total = None
    if previous:
        prev = repo.get_forecast_run(conn, int(previous[0]))
        prev_total = round(sum(c["predicted"] for c in prev["courses"]), 1)

    def line(c: dict[str, Any]) -> dict[str, Any]:
        return {"course": f"{c['code']} {c['name']}", "predicted": round(c["predicted"], 1),
                "range": [round(c["lower_bound"], 1), round(c["upper_bound"], 1)], "seats": c["capacity"],
                "sections": c["sections"], "recommended_sections": c["recommended_sections"]}

    total = round(sum(c["predicted"] for c in courses), 1)
    return {
        "target_term": run["target_term_name"], "model": run["model_name"],
        "backtest_error_wape": cands.get(run["model_name"], {}).get("wape"),
        "naive_baseline_wape": cands.get(backtest.get("baseline", ""), {}).get("wape"),
        "courses_forecast": len(courses), "total_predicted_demand": total,
        "total_seats_scheduled": sum(c["capacity"] for c in courses),
        "registered_so_far": sum(c["current_registrations"] for c in courses),
        "courses_over_capacity": len(over), "courses_under_utilized": len(under),
        "previous_forecast_total_for_same_term": prev_total,
        "most_over_capacity": [line(c) for c in over[:5]],
        "most_under_utilized": [line(c) for c in under[:5]],
    }


def load_facts(conn: Connection, batch_id: int) -> dict[str, Any]:
    batch = next((b for b in ops.load_history(conn, 200) if b["load_batch_id"] == batch_id), None)
    if batch is None:
        raise NotFoundError("load batch", batch_id)
    stats = conn.execute(text("SELECT stats FROM etl.load_batch WHERE load_batch_id = :id"),
                         {"id": batch_id}).scalar_one()
    stats = json.loads(stats) if isinstance(stats, str) else (stats or {})
    rules = conn.execute(text("""
        SELECT rule_code, action, entity, count(*)::int AS findings FROM etl.dq_issue WHERE load_batch_id = :id
        GROUP BY 1, 2, 3 ORDER BY findings DESC LIMIT 12"""), {"id": batch_id}).mappings().all()
    return {
        "file": batch["source_file"], "status": batch["status"], "error": batch["error"],
        "data_loaded": ("the full workbook (every table)" if batch["scope"] == "workbook"
                        else f"only {LABELS.get(batch['scope'], batch['scope']).lower()} (other data unchanged)"),
        "rows_read": batch["rows_read"], "rows_rejected": batch["rows_rejected"],
        "rows_inserted": batch["rows_inserted"], "rows_updated": batch["rows_updated"],
        "tables": {name: {k: v for k, v in t.items() if k in ("read", "rejected", "inserted", "updated",
                                                               "missing_from_source")}
                   for name, t in (stats.get("tables") or {}).items()},
        "findings_by_rule": [{**dict(r), "what_it_checks": ops.RULE_DESCRIPTIONS.get(r["rule_code"], "")}
                             for r in rules],
    }


# ---------------------------------------------------------------- generation

def _generate(conn: Connection, kind: str, what: str, facts: dict[str, Any], settings: Settings,
              user_id: int | None, chat: Chat | None, request_id: str | None) -> str:
    check_budget(conn, user_id, settings)
    chat = chat or make_chat(settings)
    started = time.perf_counter()
    messages = [{"role": "system", "content": SUMMARY_PROMPT.format(what=what)},
                {"role": "user", "content": json.dumps(facts, default=str)}]
    try:
        reply = chat(messages, None)
    except LlmError as exc:
        record(conn, kind, user_id, None, None, [], "failed", str(exc), settings.llm_model_name, None,
               None, int((time.perf_counter() - started) * 1000), request_id)
        raise
    summary = (reply.message.get("content") or "").strip()
    if not summary:
        raise LlmError("the model returned an empty summary")
    record(conn, kind, user_id, None, summary, [], "answered", None, reply.model, reply.prompt_tokens,
           reply.completion_tokens, int((time.perf_counter() - started) * 1000), request_id)
    return summary


def summarize_forecast(conn: Connection, run_id: int, settings: Settings, user_id: int | None,
                       chat: Chat | None = None, request_id: str | None = None) -> str:
    facts = forecast_facts(conn, run_id)
    summary = _generate(conn, "forecast_summary", "a briefing on this course-demand forecast", facts, settings,
                        user_id, chat, request_id)
    conn.execute(text("UPDATE analytics.forecast_run SET summary = :s, summary_at = now() WHERE forecast_run_id = :id"),
                 {"s": summary, "id": run_id})
    conn.commit()
    return summary


def summarize_load(conn: Connection, batch_id: int, settings: Settings, user_id: int | None,
                   chat: Chat | None = None, request_id: str | None = None) -> str:
    facts = load_facts(conn, batch_id)
    summary = _generate(conn, "load_summary", "a summary of this data load and its data-quality findings", facts,
                        settings, user_id, chat, request_id)
    conn.execute(text("UPDATE etl.load_batch SET summary = :s, summary_at = now() WHERE load_batch_id = :id"),
                 {"s": summary, "id": batch_id})
    conn.commit()
    return summary


def stored(conn: Connection, target: str, target_id: int) -> dict[str, Any]:
    table, key = (("analytics.forecast_run", "forecast_run_id") if target == "forecast"
                  else ("etl.load_batch", "load_batch_id"))
    row = conn.execute(text(f"SELECT summary, summary_at FROM {table} WHERE {key} = :id"),
                       {"id": target_id}).mappings().first()
    if row is None:
        raise NotFoundError("forecast run" if target == "forecast" else "load batch", target_id)
    return {"target": target, "target_id": target_id, "summary": row["summary"], "summary_at": row["summary_at"]}
