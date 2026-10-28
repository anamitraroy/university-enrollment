"""Analytics materialized views and the refresh function.

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-28

Definitions used everywhere downstream:
  seats_taken  Enrolled + Completed enrollments (occupies a seat)
  demand       seats_taken + Waitlisted (students who wanted the section)
  fill_rate    seats_taken / capacity
  drop_rate    Dropped / (seats_taken + Dropped)

Views are refreshed by analytics.refresh_all(), which the ETL calls at the end of each load.
Each has a unique index so it can also be refreshed CONCURRENTLY without blocking readers.
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

UPGRADE = [
    """
    CREATE MATERIALIZED VIEW analytics.mv_section_enrollment AS
    SELECT s.section_id,
           s.course_id,
           s.term_id,
           s.section_code,
           s.instructor_id,
           s.capacity,
           s.delivery_mode,
           s.status,
           count(e.enrollment_id) FILTER (WHERE e.enrollment_status = 'Enrolled')   AS enrolled,
           count(e.enrollment_id) FILTER (WHERE e.enrollment_status = 'Completed')  AS completed,
           count(e.enrollment_id) FILTER (WHERE e.enrollment_status = 'Waitlisted') AS waitlisted,
           count(e.enrollment_id) FILTER (WHERE e.enrollment_status = 'Dropped')    AS dropped,
           count(e.enrollment_id) FILTER (WHERE e.enrollment_status IN ('Enrolled', 'Completed')) AS seats_taken
    FROM core.sections s
    LEFT JOIN core.enrollments e ON e.section_id = s.section_id
    GROUP BY s.section_id
    WITH DATA
    """,
    "CREATE UNIQUE INDEX ux_mv_section_enrollment ON analytics.mv_section_enrollment (section_id)",
    "CREATE INDEX ix_mv_section_enrollment_course ON analytics.mv_section_enrollment (course_id, term_id)",
    """
    CREATE MATERIALIZED VIEW analytics.mv_course_term_enrollment AS
    SELECT course_id,
           term_id,
           count(*)::int          AS sections,
           sum(capacity)::int     AS capacity,
           sum(enrolled)::int     AS enrolled,
           sum(completed)::int    AS completed,
           sum(waitlisted)::int   AS waitlisted,
           sum(dropped)::int      AS dropped,
           sum(seats_taken)::int  AS seats_taken,
           (sum(seats_taken) + sum(waitlisted))::int AS demand,
           round(sum(seats_taken)::numeric / nullif(sum(capacity), 0), 4) AS fill_rate,
           round(sum(dropped)::numeric / nullif(sum(seats_taken) + sum(dropped), 0), 4) AS drop_rate
    FROM analytics.mv_section_enrollment
    GROUP BY course_id, term_id
    WITH DATA
    """,
    "CREATE UNIQUE INDEX ux_mv_course_term ON analytics.mv_course_term_enrollment (course_id, term_id)",
    """
    CREATE MATERIALIZED VIEW analytics.mv_department_term_enrollment AS
    SELECT c.department_id,
           ct.term_id,
           count(DISTINCT ct.course_id)::int AS courses_offered,
           sum(ct.sections)::int     AS sections,
           sum(ct.capacity)::int     AS capacity,
           sum(ct.seats_taken)::int  AS seats_taken,
           sum(ct.waitlisted)::int   AS waitlisted,
           sum(ct.dropped)::int      AS dropped,
           sum(ct.demand)::int       AS demand,
           round(sum(ct.seats_taken)::numeric / nullif(sum(ct.capacity), 0), 4) AS fill_rate
    FROM analytics.mv_course_term_enrollment ct
    JOIN core.courses c ON c.course_id = ct.course_id
    GROUP BY c.department_id, ct.term_id
    WITH DATA
    """,
    "CREATE UNIQUE INDEX ux_mv_department_term ON analytics.mv_department_term_enrollment (department_id, term_id)",
    """
    CREATE MATERIALIZED VIEW analytics.mv_program_term_enrollment AS
    SELECT st.program_id,
           s.term_id,
           count(DISTINCT e.student_id) FILTER (WHERE e.enrollment_status IN ('Enrolled', 'Completed'))::int
               AS active_students,
           count(*) FILTER (WHERE e.enrollment_status IN ('Enrolled', 'Completed'))::int AS seats_taken,
           count(*) FILTER (WHERE e.enrollment_status = 'Waitlisted')::int AS waitlisted,
           count(*) FILTER (WHERE e.enrollment_status = 'Dropped')::int    AS dropped,
           count(*) FILTER (WHERE e.enrollment_status IN ('Enrolled', 'Completed', 'Waitlisted'))::int AS demand,
           coalesce(sum(c.credits) FILTER (WHERE e.enrollment_status IN ('Enrolled', 'Completed')), 0)::int
               AS credit_hours
    FROM core.enrollments e
    JOIN core.students st ON st.student_id = e.student_id
    JOIN core.sections s  ON s.section_id = e.section_id
    JOIN core.courses c   ON c.course_id = s.course_id
    GROUP BY st.program_id, s.term_id
    WITH DATA
    """,
    "CREATE UNIQUE INDEX ux_mv_program_term ON analytics.mv_program_term_enrollment (program_id, term_id)",
    """
    CREATE FUNCTION analytics.refresh_all(concurrent boolean DEFAULT false) RETURNS void
    LANGUAGE plpgsql AS $fn$
    DECLARE
        v text;
    BEGIN
        -- Order matters: course and department views read from the section view.
        FOREACH v IN ARRAY ARRAY['mv_section_enrollment', 'mv_course_term_enrollment',
                                 'mv_department_term_enrollment', 'mv_program_term_enrollment'] LOOP
            -- quote_ident rather than format('%I'): no percent signs reach the DB driver.
            EXECUTE 'REFRESH MATERIALIZED VIEW '
                    || CASE WHEN concurrent THEN 'CONCURRENTLY ' ELSE '' END
                    || 'analytics.' || quote_ident(v);
        END LOOP;
    END
    $fn$
    """,
]

DOWNGRADE = [
    "DROP FUNCTION IF EXISTS analytics.refresh_all(boolean)",
    "DROP MATERIALIZED VIEW IF EXISTS analytics.mv_program_term_enrollment",
    "DROP MATERIALIZED VIEW IF EXISTS analytics.mv_department_term_enrollment",
    "DROP MATERIALIZED VIEW IF EXISTS analytics.mv_course_term_enrollment",
    "DROP MATERIALIZED VIEW IF EXISTS analytics.mv_section_enrollment",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
