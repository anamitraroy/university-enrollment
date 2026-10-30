"""The functions the model may call to answer a question: read-only, aggregated, no personal data.

Each tool wraps the same repository queries the pages use. None returns anything about an individual
student (no rosters, names, emails or numbers) or about an instructor, so a question can never send
personal data to the model, whoever asks. Results are trimmed to keep prompts small.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Connection

from app import ops
from app.api import repository as repo
from app.core.config import Settings
from app.core.errors import NotFoundError
from app.core.logging import get_logger

log = get_logger("assistant.tools")

MAX_RESULT_CHARS = 12_000

_TERM_KEYS = ("term_name", "term_status", "sections", "capacity", "seats_taken", "waitlisted", "demand", "fill_rate")


def _pick(row: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    return {k: row[k] for k in keys if k in row}


def search_catalog(conn: Connection, settings: Settings, query: str, type: str = "all") -> tuple[Any, str]:  # noqa: A002
    kind = type if type in ("all", "course", "program") else "all"
    rows = repo.search(conn, query.strip()[:100], kind, 10, settings.search_similarity_threshold)
    out = [{"type": r["type"], "id": r["id"], "code": r["code"], "name": r["name"], "department": r["context"],
            "status": r["status"]} for r in rows]
    return out, f"{len(out)} match{'es' if len(out) != 1 else ''} for '{query}'"


def course_overview(conn: Connection, settings: Settings, course_id: int) -> tuple[Any, str]:
    course = repo.get_course(conn, int(course_id))
    history = [_pick(t, ("offered", *_TERM_KEYS)) for t in repo.course_enrollment(conn, int(course_id))]
    forecast = repo.course_forecast(conn, int(course_id))
    out = {"course": {k: course[k] for k in ("course_id", "code", "course_title", "credits", "course_level",
                                              "course_type", "status")},
           "department": course["department"]["department_name"], "enrollment_by_term": history,
           "latest_forecast": forecast and _pick(forecast, (
               "target_term_name", "predicted", "lower_bound", "upper_bound", "current_registrations", "capacity",
               "recommended_sections", "risk_flag", "model_name"))}
    return out, f"{course['code']} {course['course_title']}: {sum(t['offered'] for t in history)} terms offered"


def program_overview(conn: Connection, settings: Settings, program_id: int) -> tuple[Any, str]:
    program = repo.get_program(conn, int(program_id))
    history = [_pick(t, ("term_name", "term_status", "active_students", "seats_taken", "waitlisted", "dropped",
                         "demand", "credit_hours")) for t in repo.program_enrollment(conn, int(program_id))]
    out = {"program": {k: program[k] for k in ("program_id", "program_code", "program_name", "degree_level",
                                                "required_credits", "status")},
           "department": program["department"]["department_name"],
           "students_by_status": program["students_by_status"], "enrollment_by_term": history}
    return out, f"{program['program_name']}: {len(history)} terms"


def section_overview(conn: Connection, settings: Settings, section_id: int) -> tuple[Any, str]:
    s = repo.get_section(conn, int(section_id))
    keys = ("section_id", "section_code", "course_code", "course_title", "term_name", "term_status", "capacity",
            "delivery_mode", "status", "meeting_pattern", "enrolled", "completed", "waitlisted", "dropped",
            "seats_taken", "fill_rate", "drop_rate", "enrollment_types", "grades", "programs", "activity",
            "data_quality")
    return _pick(s, keys), f"section {s['section_code']} ({s['term_name']})"   # no instructor, no roster


def course_sections(conn: Connection, settings: Settings, course_id: int,
                    term_name: str | None = None) -> tuple[Any, str]:
    rows = repo.course_sections(conn, int(course_id), None)
    if term_name:
        rows = [r for r in rows if r["term_name"].lower() == term_name.lower()]
    out = [_pick(r, ("section_id", "section_code", "term_name", "term_status", "delivery_mode", "status", "capacity",
                     "seats_taken", "waitlisted", "dropped", "fill_rate")) for r in rows]
    return out, f"{len(out)} sections"


def term_trends(conn: Connection, settings: Settings) -> tuple[Any, str]:
    rows = [_pick(t, (*_TERM_KEYS, "courses_offered", "dropped", "drop_rate")) for t in repo.term_trends(conn)]
    return rows, f"{len(rows)} terms, institution-wide"


def department_trends(conn: Connection, settings: Settings, department: str | None = None) -> tuple[Any, str]:
    depts = repo.department_trends(conn)
    if department:
        needle = department.lower()
        depts = [d for d in depts if needle in (d["department_code"].lower(), d["department_name"].lower())
                 or needle in d["department_name"].lower()]
    out = [{"department": d["department_name"], "code": d["department_code"], "college": d["college_name"],
            "terms": [_pick(t, ("term_name", "term_status", "sections", "capacity", "seats_taken", "waitlisted",
                                "demand", "fill_rate")) for t in d["terms"]]} for d in depts]
    return out, f"{len(out)} department{'s' if len(out) != 1 else ''}"


def latest_forecast(conn: Connection, settings: Settings, risk_flag: str | None = None,
                    limit: int = 25) -> tuple[Any, str]:
    run = repo.get_forecast_run(conn, repo.latest_forecast_run_id(conn, None))
    courses = run["courses"]
    if risk_flag in ("over_capacity", "under_utilized", "ok"):
        courses = [c for c in courses if c["risk_flag"] == risk_flag]
    backtest = run.get("backtest") or {}
    cands = {c["model"]: c for c in backtest.get("candidates", [])}
    out = {
        "forecast_run_id": run["forecast_run_id"], "target_term": run["target_term_name"],
        "model": run["model_name"], "created_at": run["created_at"],
        "backtest_wape": cands.get(run["model_name"], {}).get("wape"),
        "baseline_wape": cands.get(backtest.get("baseline", ""), {}).get("wape"),
        "totals": {"predicted": round(sum(c["predicted"] for c in run["courses"]), 1),
                   "capacity": sum(c["capacity"] for c in run["courses"]),
                   "registered_so_far": sum(c["current_registrations"] for c in run["courses"]),
                   "courses": len(run["courses"]),
                   "by_risk": {f: sum(c["risk_flag"] == f for c in run["courses"])
                               for f in ("over_capacity", "under_utilized", "ok")}},
        "courses": [_pick(c, ("code", "name", "department_name", "sections", "capacity", "current_registrations",
                              "predicted", "lower_bound", "upper_bound", "recommended_sections", "risk_flag"))
                    for c in courses[:max(1, min(int(limit), 60))]],
        "departments": [_pick(d, ("name", "capacity", "predicted", "lower_bound", "upper_bound", "risk_flag"))
                        for d in run["departments"]],
    }
    return out, f"forecast for {run['target_term_name']}: {len(out['courses'])} courses listed"


def data_quality(conn: Connection, settings: Settings) -> tuple[Any, str]:
    rules = ops.data_quality_summary(conn)
    return rules, f"{len(rules)} data-quality rules with findings"


# ---------------------------------------------------------------- registry

_INT = {"type": "integer"}
_STR = {"type": "string"}

TOOLS: dict[str, tuple[Callable[..., tuple[Any, str]], str, dict[str, Any], list[str]]] = {
    "search_catalog": (search_catalog, "Find courses and programs by code or name (typo-tolerant). Use first to "
                       "get the id of a course or program the user names.",
                       {"query": _STR, "type": {"type": "string", "enum": ["all", "course", "program"]}}, ["query"]),
    "course_overview": (course_overview, "A course's details, its enrollment in every term (sections, capacity, "
                        "seats taken, waitlist, demand, fill rate) and its line in the latest forecast.",
                        {"course_id": _INT}, ["course_id"]),
    "course_sections": (course_sections, "The sections of a course, optionally in one term (e.g. 'Fall 2026'), "
                        "with seats, waitlist and fill rate.", {"course_id": _INT, "term_name": _STR}, ["course_id"]),
    "section_overview": (section_overview, "One section in detail: seats, grade distribution, which programs its "
                         "students come from, activity counts, data-quality findings. No student or instructor data.",
                         {"section_id": _INT}, ["section_id"]),
    "program_overview": (program_overview, "A program's details, students by status, and the enrollments its "
                         "students took per term.", {"program_id": _INT}, ["program_id"]),
    "term_trends": (term_trends, "Institution-wide enrollment per term: sections, courses, capacity, seats taken, "
                    "waitlist, demand, fill and drop rates.", {}, []),
    "department_trends": (department_trends, "Enrollment per department per term; optionally one department by "
                          "code or name.", {"department": _STR}, []),
    "latest_forecast": (latest_forecast, "The latest course-demand forecast: target term, model and its backtest "
                        "error, totals, per-course predictions with 80% ranges, capacity flags and recommended "
                        "sections (optionally only one risk flag), and department totals.",
                        {"risk_flag": {"type": "string", "enum": ["over_capacity", "under_utilized", "ok"]},
                         "limit": _INT}, []),
    "data_quality": (data_quality, "Data-quality findings in the latest load, per rule, with what each rule checks.",
                     {}, []),
}

TOOL_SPECS: list[dict[str, Any]] = [
    {"type": "function", "function": {"name": name, "description": desc,
                                      "parameters": {"type": "object", "properties": props, "required": req,
                                                     "additionalProperties": False}}}
    for name, (_, desc, props, req) in TOOLS.items()
]


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return str(value)


def run_tool(conn: Connection, settings: Settings, name: str, arguments: dict[str, Any]) -> tuple[str, str, bool]:
    """(JSON result for the model, short summary for the UI, ok). Errors go back to the model as data."""
    entry = TOOLS.get(name)
    if entry is None:
        return json.dumps({"error": f"unknown tool {name}"}), f"unknown tool {name}", False
    fn, _, props, required = entry
    args = {k: v for k, v in arguments.items() if k in props}
    missing = [k for k in required if k not in args]
    if missing:
        return json.dumps({"error": f"missing arguments: {missing}"}), "missing arguments", False
    try:
        result, summary = fn(conn, settings, **args)
    except NotFoundError as exc:
        conn.rollback()
        missing_entity = f"no {exc.entity} with id {exc.entity_id}"
        return json.dumps({"error": missing_entity}), missing_entity, False
    except ValueError as exc:   # e.g. an id that isn't a number
        conn.rollback()
        return json.dumps({"error": f"invalid arguments: {exc}"}), "invalid arguments", False
    except Exception:
        conn.rollback()
        log.exception("assistant.tool_failed", tool=name)
        return json.dumps({"error": "the tool failed; answer without it"}), "tool failed", False
    text = json.dumps(result, default=_jsonable)
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + '..."(truncated)"'
    return text, summary, True
