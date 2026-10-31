"""Read queries for the catalog API. Plain SQL against core tables and analytics views."""

import re
from typing import Any

from sqlalchemy import Connection, text

from app.core.errors import NotFoundError

MAX_TOKENS = 5
MAX_TOKEN_LEN = 40

_TERM_COLS = "t.term_id, t.term_name, t.season, t.term_seq, t.status AS term_status"


def _rows(conn: Connection, sql: str, **params: Any) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(text(sql), params).mappings().all()]


def _one(conn: Connection, sql: str, entity: str, entity_id: Any, **params: Any) -> dict[str, Any]:
    row = conn.execute(text(sql), params).mappings().first()
    if row is None:
        raise NotFoundError(entity, entity_id)
    return dict(row)


def tokenize(query: str) -> tuple[list[str], list[str]]:
    """Split a search string into at most MAX_TOKENS tokens.

    Returns (tokens, patterns): raw tokens for similarity scoring, and LIKE patterns with the
    user's own % _ \\ escaped so they match literally.
    """
    tokens = [t[:MAX_TOKEN_LEN] for t in query.split() if t][:MAX_TOKENS]
    patterns = ["%" + re.sub(r"([\\%_])", r"\\\1", t) + "%" for t in tokens]
    return tokens, patterns


def list_terms(conn: Connection) -> list[dict[str, Any]]:
    return _rows(conn, "SELECT term_id, term_name, season, term_seq, start_date, end_date, status "
                       "FROM core.terms ORDER BY term_seq")


# Every token must match its column: as a substring, or as a fuzzy word match (pg_trgm's <%).
_MATCH = """(cardinality(CAST(:tokens AS text[])) = 0 OR (
              SELECT bool_and({col} ILIKE x.pat OR x.tok <% {col})
              FROM unnest(CAST(:tokens AS text[]), CAST(:patterns AS text[])) AS x(tok, pat)))"""


def _prepare(conn: Connection, query: str, threshold: float) -> tuple[list[str], list[str]]:
    """The query's tokens and ILIKE patterns; sets the fuzzy-match threshold for this transaction."""
    conn.execute(text("SELECT set_config('pg_trgm.word_similarity_threshold', :t, true)"), {"t": str(threshold)})
    return tokenize(query)


def search(conn: Connection, query: str, kind: str, limit: int, threshold: float) -> list[dict[str, Any]]:
    """Every token must match (substring or fuzzy word match); results ranked by mean similarity.

    The trigram GIN indexes on search_text serve both the ILIKE and the <% (word similarity) tests.
    An empty query browses the catalog alphabetically.
    """
    tokens, patterns = _prepare(conn, query, threshold)
    match = _MATCH
    score = """COALESCE((SELECT avg(word_similarity(tok, {col}))
                         FROM unnest(CAST(:tokens AS text[])) AS tok), 0)"""
    parts = []
    if kind in ("all", "course"):
        parts.append(f"""
            SELECT 'course' AS type, c.course_id AS id, c.subject_code || ' ' || c.course_number AS code,
                   c.course_title AS name, d.department_name AS context, c.course_level AS detail,
                   c.status, {score.format(col='c.search_text')} AS score
            FROM core.courses c JOIN core.departments d ON d.department_id = c.department_id
            WHERE {match.format(col='c.search_text')}""")
    if kind in ("all", "program"):
        parts.append(f"""
            SELECT 'program' AS type, p.program_id AS id, p.program_code AS code,
                   p.program_name AS name, d.department_name AS context, p.degree_level AS detail,
                   p.status, {score.format(col='p.search_text')} AS score
            FROM core.programs p JOIN core.departments d ON d.department_id = p.department_id
            WHERE {match.format(col='p.search_text')}""")
    sql = " UNION ALL ".join(parts) + " ORDER BY score DESC, type DESC, code LIMIT :limit"
    return _rows(conn, sql, tokens=tokens, patterns=patterns, limit=limit)


def search_totals(conn: Connection, query: str, threshold: float) -> dict[str, int]:
    """How many courses and programs match `query` (all of them for an empty query), whatever the type filter
    and limit, so the page can say "20 of 120" and label each tab. Same matching rule as search()."""
    tokens, patterns = _prepare(conn, query, threshold)
    match = _MATCH
    row = conn.execute(text(f"""
        SELECT (SELECT count(*) FROM core.courses c WHERE {match.format(col='c.search_text')})::int AS course,
               (SELECT count(*) FROM core.programs p WHERE {match.format(col='p.search_text')})::int AS program"""),
                       {"tokens": tokens, "patterns": patterns}).mappings().one()
    return dict(row)


def get_course(conn: Connection, course_id: int) -> dict[str, Any]:
    row = _one(conn, """
        SELECT c.course_id, c.subject_code || ' ' || c.course_number AS code, c.subject_code, c.course_number,
               c.course_title, c.credits, c.course_level, c.course_type, c.status,
               d.department_id, d.department_code, d.department_name, d.college_name
        FROM core.courses c JOIN core.departments d ON d.department_id = c.department_id
        WHERE c.course_id = :id""", "course", course_id, id=course_id)
    return _nest_department(row)


def course_enrollment(conn: Connection, course_id: int) -> list[dict[str, Any]]:
    get_course(conn, course_id)  # 404 for unknown courses rather than an empty history
    return _rows(conn, f"""
        SELECT {_TERM_COLS},
               (x.course_id IS NOT NULL) AS offered,
               COALESCE(x.sections, 0) AS sections, COALESCE(x.capacity, 0) AS capacity,
               COALESCE(x.enrolled, 0) AS enrolled, COALESCE(x.completed, 0) AS completed,
               COALESCE(x.waitlisted, 0) AS waitlisted, COALESCE(x.dropped, 0) AS dropped,
               COALESCE(x.seats_taken, 0) AS seats_taken, COALESCE(x.demand, 0) AS demand,
               x.fill_rate::float AS fill_rate, x.drop_rate::float AS drop_rate
        FROM core.terms t
        LEFT JOIN analytics.mv_course_term_enrollment x ON x.term_id = t.term_id AND x.course_id = :id
        ORDER BY t.term_seq""", id=course_id)


def course_sections(conn: Connection, course_id: int, term_id: int | None) -> list[dict[str, Any]]:
    get_course(conn, course_id)
    return _rows(conn, """
        SELECT s.section_id, s.section_code, s.term_id, t.term_name, t.status AS term_status,
               i.first_name || ' ' || i.last_name AS instructor_name, s.delivery_mode, cs.meeting_pattern,
               s.status, s.capacity, s.seats_taken, s.waitlisted, s.dropped,
               round(s.seats_taken::numeric / s.capacity, 4)::float AS fill_rate
        FROM analytics.mv_section_enrollment s
        JOIN core.sections cs   ON cs.section_id = s.section_id
        JOIN core.terms t       ON t.term_id = s.term_id
        JOIN core.instructors i ON i.instructor_id = s.instructor_id
        WHERE s.course_id = :id AND (CAST(:term_id AS integer) IS NULL OR s.term_id = :term_id)
        ORDER BY t.term_seq DESC, s.section_code, s.section_id""", id=course_id, term_id=term_id)


def get_program(conn: Connection, program_id: int) -> dict[str, Any]:
    row = _one(conn, """
        SELECT p.program_id, p.program_code, p.program_name, p.degree_level, p.required_credits, p.status,
               d.department_id, d.department_code, d.department_name, d.college_name
        FROM core.programs p JOIN core.departments d ON d.department_id = p.department_id
        WHERE p.program_id = :id""", "program", program_id, id=program_id)
    counts = _rows(conn, "SELECT status, count(*)::int AS n FROM core.students WHERE program_id = :id "
                         "GROUP BY status ORDER BY status", id=program_id)
    row["students_by_status"] = {c["status"]: c["n"] for c in counts}
    return _nest_department(row)


def program_enrollment(conn: Connection, program_id: int) -> list[dict[str, Any]]:
    get_program(conn, program_id)
    return _rows(conn, f"""
        SELECT {_TERM_COLS},
               COALESCE(x.active_students, 0) AS active_students, COALESCE(x.seats_taken, 0) AS seats_taken,
               COALESCE(x.waitlisted, 0) AS waitlisted, COALESCE(x.dropped, 0) AS dropped,
               COALESCE(x.demand, 0) AS demand, COALESCE(x.credit_hours, 0) AS credit_hours
        FROM core.terms t
        LEFT JOIN analytics.mv_program_term_enrollment x ON x.term_id = t.term_id AND x.program_id = :id
        ORDER BY t.term_seq""", id=program_id)


def program_courses(conn: Connection, program_id: int) -> dict[str, Any]:
    """The courses of a program. The data has no curriculum, so they are the courses of the program's own
    department and every other course its students have taken (a seat or a waitlist place, in any term), with
    how many of its students took each, overall and in the current (Active) term."""
    program = get_program(conn, program_id)   # 404 for an unknown program
    current = conn.execute(text("SELECT term_id, term_name FROM core.terms WHERE status = 'Active' "
                                "ORDER BY term_seq DESC LIMIT 1")).mappings().first()
    courses = _rows(conn, """
        WITH taken AS (
            SELECT s.course_id,
                   count(DISTINCT e.student_id) AS students,
                   count(*) FILTER (WHERE e.enrollment_status IN ('Enrolled', 'Completed')) AS seats_taken,
                   count(DISTINCT e.student_id) FILTER (WHERE s.term_id = CAST(:current AS integer)) AS students_now
            FROM core.enrollments e
            JOIN core.students st ON st.student_id = e.student_id
            JOIN core.sections s  ON s.section_id = e.section_id
            WHERE st.program_id = :id AND e.enrollment_status IN ('Enrolled', 'Completed', 'Waitlisted')
            GROUP BY s.course_id)
        SELECT c.course_id, c.subject_code || ' ' || c.course_number AS code, c.course_title, c.course_level,
               c.credits, c.status, d.department_name, (c.department_id = p.department_id) AS in_department,
               COALESCE(t.students, 0)::int AS students, COALESCE(t.seats_taken, 0)::int AS seats_taken,
               COALESCE(t.students_now, 0)::int AS students_now
        FROM core.programs p
        JOIN core.courses c     ON c.department_id = p.department_id
                                OR c.course_id IN (SELECT course_id FROM taken)
        JOIN core.departments d ON d.department_id = c.department_id
        LEFT JOIN taken t       ON t.course_id = c.course_id
        WHERE p.program_id = :id
        ORDER BY in_department DESC, students DESC, c.subject_code, c.course_number""",
                    id=program_id, current=current["term_id"] if current else None)
    return {"program_id": program["program_id"], "department_name": program["department"]["department_name"],
            "current_term_name": current["term_name"] if current else None, "courses": courses}


def last_successful_load(conn: Connection) -> dict[str, Any] | None:
    row = conn.execute(text("SELECT load_batch_id, finished_at FROM etl.load_batch WHERE status = 'succeeded' "
                            "ORDER BY finished_at DESC LIMIT 1")).mappings().first()
    return dict(row) if row else None


def _nest_department(row: dict[str, Any]) -> dict[str, Any]:
    dept_keys = ("department_id", "department_code", "department_name", "college_name")
    row["department"] = {k: row.pop(k) for k in dept_keys}
    return row


# ---------------------------------------------------------------- section drill-down

GRADE_ORDER = "ARRAY['A','A-','B+','B','B-','C+','C','C-','D+','D','D-','F','W']"


def get_section(conn: Connection, section_id: int) -> dict[str, Any]:
    row = _one(conn, """
        SELECT se.section_id, se.section_code, se.capacity, se.delivery_mode, se.status,
               se.enrolled, se.completed, se.waitlisted, se.dropped, se.seats_taken,
               round(se.seats_taken::numeric / se.capacity, 4)::float AS fill_rate,
               round(se.dropped::numeric / nullif(se.seats_taken + se.dropped, 0), 4)::float AS drop_rate,
               cs.meeting_pattern, cs.room,
               t.term_id, t.term_name, t.status AS term_status, t.start_date, t.end_date,
               c.course_id, c.subject_code || ' ' || c.course_number AS course_code, c.course_title, c.credits,
               i.instructor_id, i.first_name || ' ' || i.last_name AS instructor_name, i.rank AS instructor_rank,
               i.status AS instructor_status, d.department_name AS instructor_department
        FROM analytics.mv_section_enrollment se
        JOIN core.sections cs   ON cs.section_id = se.section_id
        JOIN core.terms t       ON t.term_id = se.term_id
        JOIN core.courses c     ON c.course_id = se.course_id
        JOIN core.instructors i ON i.instructor_id = se.instructor_id
        JOIN core.departments d ON d.department_id = i.department_id
        WHERE se.section_id = :id""", "section", section_id, id=section_id)

    row["enrollment_types"] = {r["enrollment_type"]: r["n"] for r in _rows(conn, """
        SELECT enrollment_type, count(*)::int AS n FROM core.enrollments
        WHERE section_id = :id AND enrollment_status IN ('Enrolled', 'Completed')
        GROUP BY 1 ORDER BY 1""", id=section_id)}

    # Grades only mean something once the term is closed (the ETL clears them otherwise).
    row["grades"] = _rows(conn, f"""
        SELECT final_grade AS grade, count(*)::int AS n FROM core.enrollments
        WHERE section_id = :id AND final_grade IS NOT NULL
        GROUP BY 1 ORDER BY array_position({GRADE_ORDER}, final_grade)""", id=section_id)

    row["programs"] = _rows(conn, """
        SELECT p.program_id, p.program_name, count(*)::int AS n
        FROM core.enrollments e
        JOIN core.students st ON st.student_id = e.student_id
        JOIN core.programs p  ON p.program_id = st.program_id
        WHERE e.section_id = :id AND e.enrollment_status IN ('Enrolled', 'Completed', 'Waitlisted')
        GROUP BY p.program_id, p.program_name ORDER BY n DESC, p.program_name LIMIT 8""", id=section_id)

    row["activity"] = _rows(conn, """
        SELECT activity_type, count(*)::int AS events, count(DISTINCT student_id)::int AS students,
               round(avg(duration_minutes))::int AS avg_minutes,
               count(*) FILTER (WHERE result <> 'SUCCESS')::int AS unsuccessful
        FROM core.student_activity WHERE section_id = :id
        GROUP BY 1 ORDER BY events DESC""", id=section_id)

    row["data_quality"] = _rows(conn, f"""
        WITH batch AS (
            SELECT load_batch_id FROM etl.load_batch WHERE status = 'succeeded'
            ORDER BY finished_at DESC LIMIT 1
        )
        SELECT q.rule_code, q.entity, q.action, q.severity, q.message, count(*)::int AS n
        FROM etl.dq_issue q JOIN batch b ON b.load_batch_id = q.load_batch_id
        WHERE {SECTION_FINDINGS.format(q='q.')}
        GROUP BY 1, 2, 3, 4, 5 ORDER BY q.severity = 'info', n DESC, q.rule_code""", id=section_id)
    return row


# A section's findings: on the section itself, its enrollments and its activity. `{q}` is the dq_issue alias
# with its dot (or empty); the section id is the :id parameter. Shared by the section page and its export.
SECTION_FINDINGS = """(({q}entity = 'section' AND {q}entity_id = :id)
           OR ({q}entity = 'enrollment' AND {q}entity_id IN
                (SELECT enrollment_id FROM core.enrollments WHERE section_id = :id))
           OR ({q}entity = 'student_activity' AND {q}entity_id IN
                (SELECT activity_id FROM core.student_activity WHERE section_id = :id)))"""


# ---------------------------------------------------------------- trends

def term_trends(conn: Connection) -> list[dict[str, Any]]:
    return _rows(conn, f"""
        SELECT {_TERM_COLS},
               COALESCE(sum(x.sections), 0)::int AS sections,
               COUNT(x.course_id)::int AS courses_offered,
               COALESCE(sum(x.capacity), 0)::int AS capacity,
               COALESCE(sum(x.seats_taken), 0)::int AS seats_taken,
               COALESCE(sum(x.waitlisted), 0)::int AS waitlisted,
               COALESCE(sum(x.dropped), 0)::int AS dropped,
               COALESCE(sum(x.demand), 0)::int AS demand,
               round(sum(x.seats_taken)::numeric / nullif(sum(x.capacity), 0), 4)::float AS fill_rate,
               round(sum(x.dropped)::numeric / nullif(sum(x.seats_taken) + sum(x.dropped), 0), 4)::float
                   AS drop_rate
        FROM core.terms t
        LEFT JOIN analytics.mv_course_term_enrollment x ON x.term_id = t.term_id
        GROUP BY t.term_id ORDER BY t.term_seq""")


def department_trends(conn: Connection) -> list[dict[str, Any]]:
    rows = _rows(conn, """
        SELECT d.department_id, d.department_code, d.department_name, d.college_name,
               t.term_id, t.term_name, t.season, t.term_seq, t.status AS term_status,
               COALESCE(x.sections, 0) AS sections, COALESCE(x.capacity, 0) AS capacity,
               COALESCE(x.seats_taken, 0) AS seats_taken, COALESCE(x.waitlisted, 0) AS waitlisted,
               COALESCE(x.demand, 0) AS demand, x.fill_rate::float AS fill_rate
        FROM core.departments d
        CROSS JOIN core.terms t
        LEFT JOIN analytics.mv_department_term_enrollment x
               ON x.department_id = d.department_id AND x.term_id = t.term_id
        ORDER BY d.department_name, t.term_seq""")
    departments: dict[int, dict[str, Any]] = {}
    for r in rows:
        dept = departments.setdefault(r["department_id"], {
            "department_id": r["department_id"], "department_code": r["department_code"],
            "department_name": r["department_name"], "college_name": r["college_name"], "terms": []})
        dept["terms"].append({k: r[k] for k in ("term_id", "term_name", "season", "term_seq", "term_status",
                                                "sections", "capacity", "seats_taken", "waitlisted", "demand",
                                                "fill_rate")})
    return list(departments.values())


def department_course_trends(conn: Connection, department_id: int) -> dict[str, Any]:
    """One department: its totals per term and every course's enrollment per term (courses not offered in a
    term have offered = false and zeros), for the course-by-course trends drill-down."""
    dept = _one(conn, "SELECT department_id, department_code, department_name, college_name "
                      "FROM core.departments WHERE department_id = :id", "department", department_id,
                id=department_id)
    totals = [d for d in department_trends(conn) if d["department_id"] == department_id][0]["terms"]
    rows = _rows(conn, f"""
        SELECT c.course_id, c.subject_code || ' ' || c.course_number AS code, c.course_title, c.status AS course_status,
               c.course_level, {_TERM_COLS},
               (x.course_id IS NOT NULL) AS offered,
               COALESCE(x.sections, 0) AS sections, COALESCE(x.capacity, 0) AS capacity,
               COALESCE(x.seats_taken, 0) AS seats_taken, COALESCE(x.waitlisted, 0) AS waitlisted,
               COALESCE(x.dropped, 0) AS dropped, COALESCE(x.demand, 0) AS demand, x.fill_rate::float AS fill_rate
        FROM core.courses c
        CROSS JOIN core.terms t
        LEFT JOIN analytics.mv_course_term_enrollment x ON x.course_id = c.course_id AND x.term_id = t.term_id
        WHERE c.department_id = :id
        ORDER BY c.subject_code, c.course_number, t.term_seq""", id=department_id)
    courses: dict[int, dict[str, Any]] = {}
    for r in rows:
        course = courses.setdefault(r["course_id"], {k: r[k] for k in (
            "course_id", "code", "course_title", "course_status", "course_level")} | {"terms": []})
        course["terms"].append({k: r[k] for k in (
            "term_id", "term_name", "season", "term_seq", "term_status", "offered", "sections", "capacity",
            "seats_taken", "waitlisted", "dropped", "demand", "fill_rate")})
    return {**dept, "terms": totals, "courses": list(courses.values())}


# ---------------------------------------------------------------- forecasts

_RUN_COLS = """r.forecast_run_id, r.model_name, r.status, r.target_term_id, t.term_name AS target_term_name,
               t.status AS target_term_status, r.created_by, r.created_at, r.finished_at, r.error"""
_RISK_ORDER = "array_position(ARRAY['over_capacity','under_utilized','ok'], fr.risk_flag)"


def list_forecast_runs(conn: Connection, limit: int) -> list[dict[str, Any]]:
    return _rows(conn, f"""
        SELECT {_RUN_COLS} FROM analytics.forecast_run r JOIN core.terms t ON t.term_id = r.target_term_id
        ORDER BY r.forecast_run_id DESC LIMIT :limit""", limit=limit)


def latest_forecast_run_id(conn: Connection, target_term_id: int | None) -> int:
    row = conn.execute(text("""
        SELECT forecast_run_id FROM analytics.forecast_run
        WHERE status = 'succeeded' AND (CAST(:term AS integer) IS NULL OR target_term_id = :term)
        ORDER BY forecast_run_id DESC LIMIT 1"""), {"term": target_term_id}).first()
    if row is None:
        raise NotFoundError("forecast for term", target_term_id if target_term_id else "(any)")
    return int(row[0])


def get_forecast_run(conn: Connection, run_id: int) -> dict[str, Any]:
    run = _one(conn, f"""
        SELECT {_RUN_COLS}, r.params, r.backtest
        FROM analytics.forecast_run r JOIN core.terms t ON t.term_id = r.target_term_id
        WHERE r.forecast_run_id = :id""", "forecast run", run_id, id=run_id)
    result_cols = """fr.entity_id, fr.predicted::float AS predicted, fr.lower_bound::float AS lower_bound,
                     fr.upper_bound::float AS upper_bound, fr.baseline::float AS baseline,
                     fr.current_registrations, fr.capacity, fr.recommended_sections, fr.risk_flag"""
    run["courses"] = _rows(conn, f"""
        SELECT {result_cols}, c.subject_code || ' ' || c.course_number AS code, c.course_title AS name,
               d.department_name, s.sections
        FROM analytics.forecast_result fr
        JOIN core.courses c     ON c.course_id = fr.entity_id
        JOIN core.departments d ON d.department_id = c.department_id
        LEFT JOIN analytics.mv_course_term_enrollment s
               ON s.course_id = fr.entity_id AND s.term_id = :term
        WHERE fr.forecast_run_id = :id AND fr.entity_type = 'course'
        ORDER BY {_RISK_ORDER}, code""", id=run_id, term=run["target_term_id"])
    run["departments"] = _rows(conn, f"""
        SELECT {result_cols}, d.department_code AS code, d.department_name AS name, d.department_name,
               s.sections
        FROM analytics.forecast_result fr
        JOIN core.departments d ON d.department_id = fr.entity_id
        LEFT JOIN analytics.mv_department_term_enrollment s
               ON s.department_id = fr.entity_id AND s.term_id = :term
        WHERE fr.forecast_run_id = :id AND fr.entity_type = 'department'
        ORDER BY d.department_name""", id=run_id, term=run["target_term_id"])
    return run


def course_forecast(conn: Connection, course_id: int) -> dict[str, Any] | None:
    """The course's row in the most recent successful forecast, if it was scheduled in that term."""
    get_course(conn, course_id)
    row = conn.execute(text("""
        SELECT r.forecast_run_id, r.model_name, r.target_term_id, t.term_name AS target_term_name,
               fr.predicted::float AS predicted, fr.lower_bound::float AS lower_bound,
               fr.upper_bound::float AS upper_bound, fr.baseline::float AS baseline,
               fr.current_registrations, fr.capacity, fr.recommended_sections, fr.risk_flag
        FROM analytics.forecast_result fr
        JOIN analytics.forecast_run r ON r.forecast_run_id = fr.forecast_run_id
        JOIN core.terms t ON t.term_id = r.target_term_id
        WHERE fr.entity_type = 'course' AND fr.entity_id = :id AND r.status = 'succeeded'
          AND r.forecast_run_id = (SELECT max(forecast_run_id) FROM analytics.forecast_run
                                   WHERE status = 'succeeded')"""), {"id": course_id}).mappings().first()
    return dict(row) if row else None


def section_roster(conn: Connection, section_id: int) -> list[dict[str, Any]]:
    _one(conn, "SELECT section_id FROM core.sections WHERE section_id = :id", "section", section_id, id=section_id)
    return _rows(conn, """
        SELECT e.enrollment_id, st.student_id, st.student_number, st.first_name, st.last_name, st.email,
               p.program_name, st.degree_level, e.enrollment_status, e.enrollment_type, e.enrolled_at, e.final_grade
        FROM core.enrollments e
        JOIN core.students st ON st.student_id = e.student_id
        JOIN core.programs p  ON p.program_id = st.program_id
        WHERE e.section_id = :id
        ORDER BY array_position(ARRAY['Enrolled','Completed','Waitlisted','Dropped'], e.enrollment_status),
                 st.last_name, st.first_name""", id=section_id)
