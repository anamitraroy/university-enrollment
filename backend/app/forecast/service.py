"""Load inputs from the database, run the engine, and persist a forecast run."""

import json
from typing import Any

import pandas as pd
from sqlalchemy import Connection, text

from app.core.errors import NotFoundError
from app.core.logging import get_logger
from app.forecast.engine import build_forecast

log = get_logger("forecast")

FRAME_SQL = """
    SELECT ct.course_id, c.department_id, c.course_level, t.term_id, t.term_seq, t.season,
           t.status AS term_status, ct.sections, ct.capacity, ct.demand
    FROM analytics.mv_course_term_enrollment ct
    JOIN core.terms t   ON t.term_id = ct.term_id
    JOIN core.courses c ON c.course_id = ct.course_id
"""


class ForecastInputError(ValueError):
    """The requested target term cannot be forecast (e.g. it is already closed)."""


def default_target_term(conn: Connection) -> int:
    """The earliest term still taking registrations (Planning), else the Active term."""
    row = conn.execute(text(
        "SELECT term_id FROM core.terms WHERE status IN ('Planning', 'Active') "
        "ORDER BY (status = 'Planning') DESC, term_seq LIMIT 1")).first()
    if row is None:
        raise ForecastInputError("no Active or Planning term to forecast")
    return int(row[0])


def load_frame(conn: Connection) -> pd.DataFrame:
    rows = conn.execute(text(FRAME_SQL)).mappings().all()
    frame = pd.DataFrame([dict(r) for r in rows])
    for col in ("course_id", "department_id", "term_id", "term_seq", "sections", "capacity", "demand"):
        frame[col] = frame[col].astype(int)
    return frame


def run_forecast(conn: Connection, target_term_id: int | None = None, created_by: str | None = None) -> int:
    """Create a forecast run, compute it and store the results. Returns the run id.

    The run row is committed first so a failure is recorded as status='failed' with the error.
    """
    target_term_id = target_term_id or default_target_term(conn)
    term = conn.execute(text("SELECT term_seq, status FROM core.terms WHERE term_id = :id"),
                        {"id": target_term_id}).first()
    if term is None:
        raise NotFoundError("term", target_term_id)
    if term.status == "Closed":
        raise ForecastInputError("target term is closed; its actual enrollment is already known")

    run_id = int(conn.execute(text(
        "INSERT INTO analytics.forecast_run (model_name, target_term_id, created_by) "
        "VALUES ('pending', :term, :by) RETURNING forecast_run_id"),
        {"term": target_term_id, "by": created_by}).scalar_one())
    conn.commit()

    try:
        frame = load_frame(conn)
        closed = sorted(int(s) for s in frame.loc[frame["term_status"] == "Closed", "term_seq"].unique())
        out = build_forecast(frame, int(term.term_seq), closed)
        _store_results(conn, run_id, out.courses, "course", "course_id")
        _store_results(conn, run_id, out.departments, "department", "department_id")
        conn.execute(text(
            "UPDATE analytics.forecast_run SET model_name = :model, params = CAST(:params AS jsonb), "
            "backtest = CAST(:backtest AS jsonb), status = 'succeeded', finished_at = now() "
            "WHERE forecast_run_id = :id"),
            {"model": out.model_name, "params": json.dumps(out.params), "backtest": json.dumps(out.backtest),
             "id": run_id})
        conn.commit()
    except Exception as exc:
        conn.rollback()
        conn.execute(text("UPDATE analytics.forecast_run SET status = 'failed', finished_at = now(), "
                          "error = :err WHERE forecast_run_id = :id"),
                     {"err": f"{type(exc).__name__}: {exc}"[:1000], "id": run_id})
        conn.commit()
        log.exception("forecast.failed", forecast_run_id=run_id)
        raise

    log.info("forecast.succeeded", forecast_run_id=run_id, target_term_id=target_term_id, model=out.model_name,
             courses=len(out.courses), predicted_total=round(float(out.courses["predicted"].sum()), 1))
    return run_id


def _store_results(conn: Connection, run_id: int, df: pd.DataFrame, entity_type: str, id_col: str) -> None:
    if df.empty:
        return
    params: list[dict[str, Any]] = [
        {"run": run_id, "type": entity_type, "id": int(r[id_col]), "pred": float(r["predicted"]),
         "lo": float(r["lower_bound"]), "hi": float(r["upper_bound"]), "base": float(r["baseline"]),
         "cur": int(r["current_registrations"]), "cap": int(r["capacity"]),
         "rec": int(r["recommended_sections"]), "risk": str(r["risk_flag"])}
        for _, r in df.iterrows()
    ]
    conn.execute(text(
        "INSERT INTO analytics.forecast_result (forecast_run_id, entity_type, entity_id, predicted, lower_bound, "
        "upper_bound, baseline, current_registrations, capacity, recommended_sections, risk_flag) "
        "VALUES (:run, :type, :id, :pred, :lo, :hi, :base, :cur, :cap, :rec, :risk)"), params)
