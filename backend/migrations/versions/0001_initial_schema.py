"""Initial schema: raw, etl, core, analytics and integration layers.

Revision ID: 0001
Revises:
Create Date: 2026-10-28

Layers
  raw          every source row exactly as received (JSONB), per load batch
  etl          load batches and data-quality issues
  core         validated, typed, normalized entities with real constraints
  analytics    forecast runs/results (materialized views are added in 0002)
  integration  outbox + delivery log for external systems

Allowed values in CHECK constraints mirror app/etl/spec.py; change both together.
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE SCHEMA raw;
CREATE SCHEMA etl;
CREATE SCHEMA core;
CREATE SCHEMA analytics;
CREATE SCHEMA integration;

-- ---------------------------------------------------------------- etl
CREATE TABLE etl.load_batch (
    load_batch_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_file     text        NOT NULL,
    file_sha256     char(64)    NOT NULL,
    status          text        NOT NULL DEFAULT 'running'
                    CHECK (status IN ('running', 'succeeded', 'failed')),
    started_at      timestamptz NOT NULL DEFAULT now(),
    finished_at     timestamptz,
    stats           jsonb,
    error           text
);
CREATE INDEX ix_load_batch_sha ON etl.load_batch (file_sha256, status);

CREATE TABLE etl.dq_issue (
    dq_issue_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    load_batch_id   bigint      NOT NULL REFERENCES etl.load_batch ON DELETE CASCADE,
    rule_code       text        NOT NULL,
    severity        text        NOT NULL CHECK (severity IN ('error', 'warning')),
    action          text        NOT NULL CHECK (action IN ('rejected', 'flagged', 'corrected')),
    entity          text        NOT NULL,
    entity_id       bigint,
    message         text        NOT NULL,
    details         jsonb,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_dq_issue_batch_rule ON etl.dq_issue (load_batch_id, rule_code);
CREATE INDEX ix_dq_issue_entity     ON etl.dq_issue (entity, entity_id);

-- ---------------------------------------------------------------- raw
CREATE TABLE raw.source_row (
    load_batch_id   bigint  NOT NULL REFERENCES etl.load_batch ON DELETE CASCADE,
    sheet           text    NOT NULL,
    row_num         integer NOT NULL,
    data            jsonb   NOT NULL,
    PRIMARY KEY (load_batch_id, sheet, row_num)
);

-- ---------------------------------------------------------------- core
CREATE TABLE core.departments (
    department_id    integer PRIMARY KEY,
    department_code  text NOT NULL UNIQUE,
    department_name  text NOT NULL,
    college_name     text NOT NULL
);

CREATE TABLE core.programs (
    program_id        integer PRIMARY KEY,
    department_id     integer NOT NULL REFERENCES core.departments,
    program_code      text    NOT NULL UNIQUE,
    program_name      text    NOT NULL,
    degree_level      text    NOT NULL CHECK (degree_level IN ('Bachelor', 'Master', 'Doctorate')),
    required_credits  integer NOT NULL CHECK (required_credits > 0),
    status            text    NOT NULL CHECK (status IN ('Active', 'Inactive')),
    search_text       text GENERATED ALWAYS AS (program_code || ' ' || program_name) STORED
);
CREATE INDEX ix_programs_department ON core.programs (department_id);
CREATE INDEX ix_programs_search_trgm ON core.programs USING gin (search_text gin_trgm_ops);

CREATE TABLE core.terms (
    term_id     integer PRIMARY KEY,
    term_name   text    NOT NULL UNIQUE,
    season      text    NOT NULL CHECK (season IN ('Fall', 'Spring', 'Summer')),
    term_seq    integer NOT NULL UNIQUE,
    start_date  date    NOT NULL,
    end_date    date    NOT NULL,
    status      text    NOT NULL CHECK (status IN ('Closed', 'Active', 'Planning')),
    CHECK (end_date > start_date)
);

CREATE TABLE core.students (
    student_id         integer PRIMARY KEY,
    student_number     text    NOT NULL UNIQUE,
    first_name         text    NOT NULL,
    last_name          text    NOT NULL,
    email              text    NOT NULL UNIQUE,
    program_id         integer NOT NULL REFERENCES core.programs,
    department_id      integer NOT NULL REFERENCES core.departments,
    degree_level       text    NOT NULL CHECK (degree_level IN ('Bachelor', 'Master', 'Doctorate')),
    entry_year         integer NOT NULL CHECK (entry_year BETWEEN 1950 AND 2100),
    status             text    NOT NULL CHECK (status IN ('Active', 'Graduated', 'Leave', 'Withdrawn')),
    study_load         text    NOT NULL CHECK (study_load IN ('Full-Time', 'Part-Time')),
    cumulative_gpa     numeric(3,2) NOT NULL CHECK (cumulative_gpa BETWEEN 0 AND 4),
    credits_completed  integer NOT NULL CHECK (credits_completed >= 0)
);
CREATE INDEX ix_students_program    ON core.students (program_id);
CREATE INDEX ix_students_department ON core.students (department_id);

CREATE TABLE core.instructors (
    instructor_id   integer PRIMARY KEY,
    department_id   integer NOT NULL REFERENCES core.departments,
    faculty_number  text    NOT NULL UNIQUE,
    first_name      text    NOT NULL,
    last_name       text    NOT NULL,
    email           text    NOT NULL UNIQUE,
    rank            text    NOT NULL CHECK (rank IN ('Lecturer', 'Assistant Professor',
                                                     'Associate Professor', 'Professor')),
    status          text    NOT NULL CHECK (status IN ('Active', 'Sabbatical', 'Inactive'))
);
CREATE INDEX ix_instructors_department ON core.instructors (department_id);

CREATE TABLE core.courses (
    course_id      integer PRIMARY KEY,
    department_id  integer NOT NULL REFERENCES core.departments,
    subject_code   text    NOT NULL,
    course_number  integer NOT NULL,
    course_title   text    NOT NULL,
    credits        integer NOT NULL CHECK (credits > 0),
    course_level   text    NOT NULL CHECK (course_level IN ('Undergraduate', 'Graduate')),
    course_type    text    NOT NULL CHECK (course_type IN ('Lecture', 'Lecture/Lab', 'Seminar', 'Lab')),
    status         text    NOT NULL CHECK (status IN ('Active', 'Inactive')),
    search_text    text GENERATED ALWAYS AS
                   (subject_code || ' ' || course_number::text || ' ' || course_title) STORED,
    UNIQUE (subject_code, course_number)
);
CREATE INDEX ix_courses_department ON core.courses (department_id);
CREATE INDEX ix_courses_search_trgm ON core.courses USING gin (search_text gin_trgm_ops);

CREATE TABLE core.sections (
    section_id       integer PRIMARY KEY,
    course_id        integer NOT NULL REFERENCES core.courses,
    term_id          integer NOT NULL REFERENCES core.terms,
    section_code     text    NOT NULL,
    instructor_id    integer NOT NULL REFERENCES core.instructors,
    capacity         integer NOT NULL CHECK (capacity > 0),
    meeting_pattern  text    NOT NULL,
    room             text    NOT NULL,
    delivery_mode    text    NOT NULL CHECK (delivery_mode IN ('In Person', 'Online', 'Hybrid')),
    status           text    NOT NULL CHECK (status IN ('Open', 'Closed', 'Completed', 'Cancelled'))
);
-- section_code is not unique per term in the source data (flagged by the ETL), so no UNIQUE here.
CREATE INDEX ix_sections_term_course ON core.sections (term_id, course_id);
CREATE INDEX ix_sections_course      ON core.sections (course_id);
CREATE INDEX ix_sections_instructor  ON core.sections (instructor_id);

CREATE TABLE core.enrollments (
    enrollment_id      integer PRIMARY KEY,
    student_id         integer     NOT NULL REFERENCES core.students,
    section_id         integer     NOT NULL REFERENCES core.sections,
    term_id            integer     NOT NULL REFERENCES core.terms,
    enrollment_status  text        NOT NULL CHECK (enrollment_status IN
                                   ('Enrolled', 'Completed', 'Dropped', 'Waitlisted')),
    enrolled_at        timestamptz NOT NULL,
    final_grade        text CHECK (final_grade IN ('A', 'A-', 'B+', 'B', 'B-', 'C+', 'C', 'C-',
                                                   'D+', 'D', 'D-', 'F', 'W')),
    final_score        numeric(5,2) CHECK (final_score BETWEEN 0 AND 100),
    enrollment_type    text        NOT NULL CHECK (enrollment_type IN ('Regular', 'Repeat', 'Audit')),
    UNIQUE (student_id, section_id)
);
CREATE INDEX ix_enrollments_section_status ON core.enrollments (section_id, enrollment_status);
CREATE INDEX ix_enrollments_term           ON core.enrollments (term_id);

CREATE TABLE core.student_activity (
    activity_id       integer PRIMARY KEY,
    student_id        integer     NOT NULL REFERENCES core.students,
    section_id        integer     NOT NULL REFERENCES core.sections,
    event_at          timestamptz NOT NULL,
    activity_type     text        NOT NULL CHECK (activity_type IN ('LMS_LOGIN', 'CONTENT_VIEW',
                                  'ASSIGNMENT_SUBMIT', 'QUIZ_ATTEMPT', 'CLASS_ATTENDANCE')),
    result            text        NOT NULL CHECK (result IN ('SUCCESS', 'FAILURE', 'ABSENT')),
    duration_minutes  integer     NOT NULL CHECK (duration_minutes >= 0)
);
CREATE INDEX ix_activity_section_time ON core.student_activity (section_id, event_at);
CREATE INDEX ix_activity_student      ON core.student_activity (student_id);

-- ---------------------------------------------------------------- integration
-- One row per delivery attempt. Historical rows come from the dataset (source='dataset');
-- the outbox worker appends rows with source='app'.
CREATE TABLE integration.events (
    integration_event_id  bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    source                text        NOT NULL DEFAULT 'app' CHECK (source IN ('dataset', 'app')),
    target_system         text        NOT NULL,
    event_type            text        NOT NULL,
    idempotency_key       text        NOT NULL,
    attempt_number        integer     NOT NULL CHECK (attempt_number >= 1),
    result                text        NOT NULL CHECK (result IN ('SUCCESS', 'RETRYING', 'FAILURE')),
    http_status           integer,
    requested_at          timestamptz NOT NULL,
    completed_at          timestamptz,
    error_message         text,
    request_id            text,
    outbox_id             bigint,
    UNIQUE (idempotency_key, attempt_number)
);
CREATE INDEX ix_events_target_time ON integration.events (target_system, requested_at DESC);

CREATE TABLE integration.outbox (
    outbox_id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    target_system    text        NOT NULL,
    event_type       text        NOT NULL,
    aggregate_type   text        NOT NULL,
    aggregate_id     text        NOT NULL,
    idempotency_key  text        NOT NULL UNIQUE,
    payload          jsonb       NOT NULL,
    status           text        NOT NULL DEFAULT 'pending'
                     CHECK (status IN ('pending', 'in_flight', 'delivered', 'failed')),
    attempts         integer     NOT NULL DEFAULT 0,
    next_attempt_at  timestamptz NOT NULL DEFAULT now(),
    last_error       text,
    request_id       text,
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_outbox_due ON integration.outbox (next_attempt_at) WHERE status = 'pending';

ALTER TABLE integration.events
    ADD CONSTRAINT fk_events_outbox FOREIGN KEY (outbox_id) REFERENCES integration.outbox;

-- ---------------------------------------------------------------- analytics
CREATE TABLE analytics.forecast_run (
    forecast_run_id  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    model_name       text        NOT NULL,
    params           jsonb       NOT NULL DEFAULT '{}'::jsonb,
    target_term_id   integer     NOT NULL REFERENCES core.terms,
    status           text        NOT NULL DEFAULT 'running'
                     CHECK (status IN ('running', 'succeeded', 'failed')),
    backtest         jsonb,
    created_by       text,
    created_at       timestamptz NOT NULL DEFAULT now(),
    finished_at      timestamptz,
    error            text
);

CREATE TABLE analytics.forecast_result (
    forecast_run_id        bigint   NOT NULL REFERENCES analytics.forecast_run ON DELETE CASCADE,
    entity_type            text     NOT NULL CHECK (entity_type IN ('course', 'program', 'department')),
    entity_id              integer  NOT NULL,
    predicted              numeric(10,2) NOT NULL,
    lower_bound            numeric(10,2),
    upper_bound            numeric(10,2),
    baseline               numeric(10,2),
    current_registrations  integer,
    capacity               integer,
    recommended_sections   integer,
    risk_flag              text CHECK (risk_flag IN ('over_capacity', 'under_utilized', 'ok')),
    PRIMARY KEY (forecast_run_id, entity_type, entity_id)
);
"""

DOWNGRADE = r"""
DROP SCHEMA IF EXISTS analytics CASCADE;
DROP SCHEMA IF EXISTS integration CASCADE;
DROP SCHEMA IF EXISTS core CASCADE;
DROP SCHEMA IF EXISTS raw CASCADE;
DROP SCHEMA IF EXISTS etl CASCADE;
"""


def _statements(script: str) -> list[str]:
    """One statement per execute call, so no driver needs multi-statement support."""
    statements = []
    for chunk in script.split(";\n"):
        code = "\n".join(ln for ln in chunk.splitlines() if not ln.strip().startswith("--")).strip()
        if code:
            statements.append(code.rstrip(";"))
    return statements


def upgrade() -> None:
    for statement in _statements(UPGRADE):
        op.execute(statement)


def downgrade() -> None:
    for statement in _statements(DOWNGRADE):
        op.execute(statement)
