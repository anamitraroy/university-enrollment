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


def search(conn: Connection, query: str, kind: str, limit: int, threshold: float) -> list[dict[str, Any]]:
    """Every token must match (substring or fuzzy word match); results ranked by mean similarity.

    The trigram GIN indexes on search_text serve both the ILIKE and the <% (word similarity) tests.
    An empty query browses the catalog alphabetically.
    """
    tokens, patterns = tokenize(query)
    conn.execute(text("SELECT set_config('pg_trgm.word_similarity_threshold', :t, true)"),
                 {"t": str(threshold)})

    match = """(cardinality(CAST(:tokens AS text[])) = 0 OR (
                  SELECT bool_and({col} ILIKE x.pat OR x.tok <% {col})
                  FROM unnest(CAST(:tokens AS text[]), CAST(:patterns AS text[])) AS x(tok, pat)))"""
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


def last_successful_load(conn: Connection) -> dict[str, Any] | None:
    row = conn.execute(text("SELECT load_batch_id, finished_at FROM etl.load_batch WHERE status = 'succeeded' "
                            "ORDER BY finished_at DESC LIMIT 1")).mappings().first()
    return dict(row) if row else None


def _nest_department(row: dict[str, Any]) -> dict[str, Any]:
    dept_keys = ("department_id", "department_code", "department_name", "college_name")
    row["department"] = {k: row.pop(k) for k in dept_keys}
    return row
