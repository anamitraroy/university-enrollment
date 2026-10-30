"""Declarative description of every source sheet and the core table it loads into.

One spec drives extraction (required columns), validation (types, required, allowed values,
ranges, keys, foreign keys) and loading (column order, primary key for upserts).
Allowed values mirror the CHECK constraints in migrations/versions/0001_initial_schema.py.
"""

from dataclasses import dataclass, field
from typing import Literal

ColType = Literal["int", "str", "float", "date", "datetime"]


@dataclass(frozen=True)
class Column:
    name: str
    type: ColType
    required: bool = True
    allowed: tuple[str, ...] | None = None
    min: float | None = None
    max: float | None = None


@dataclass(frozen=True)
class ForeignKey:
    column: str
    ref_table: str  # key into TABLES


@dataclass(frozen=True)
class TableSpec:
    name: str        # entity name used in issues and as the key in TABLES
    sheet: str       # source sheet
    target: str      # qualified destination table
    pk: str
    columns: tuple[Column, ...]
    unique: tuple[tuple[str, ...], ...] = ()
    fks: tuple[ForeignKey, ...] = ()
    derived: tuple[str, ...] = field(default=())  # columns added by transform, loaded too

    @property
    def source_columns(self) -> list[str]:
        return [c.name for c in self.columns]

    @property
    def load_columns(self) -> list[str]:
        return [*self.source_columns, *self.derived]


DEGREE_LEVELS = ("Bachelor", "Master", "Doctorate")
GRADES = ("A", "A-", "B+", "B", "B-", "C+", "C", "C-", "D+", "D", "D-", "F", "W")

DEPARTMENTS = TableSpec(
    name="department", sheet="Departments", target="core.departments", pk="department_id",
    columns=(
        Column("department_id", "int", min=1),
        Column("department_code", "str"),
        Column("department_name", "str"),
        Column("college_name", "str"),
    ),
    unique=(("department_code",),),
)

PROGRAMS = TableSpec(
    name="program", sheet="Programs", target="core.programs", pk="program_id",
    columns=(
        Column("program_id", "int", min=1),
        Column("department_id", "int"),
        Column("program_code", "str"),
        Column("program_name", "str"),
        Column("degree_level", "str", allowed=DEGREE_LEVELS),
        Column("required_credits", "int", min=1),
        Column("status", "str", allowed=("Active", "Inactive")),
    ),
    unique=(("program_code",),),
    fks=(ForeignKey("department_id", "department"),),
)

TERMS = TableSpec(
    name="term", sheet="Terms", target="core.terms", pk="term_id",
    columns=(
        Column("term_id", "int", min=1),
        Column("term_name", "str"),
        Column("start_date", "date"),
        Column("end_date", "date"),
        Column("status", "str", allowed=("Closed", "Active", "Planning")),
    ),
    unique=(("term_name",),),
    derived=("season", "term_seq"),
)

STUDENTS = TableSpec(
    name="student", sheet="Students", target="core.students", pk="student_id",
    columns=(
        Column("student_id", "int", min=1),
        Column("student_number", "str"),
        Column("first_name", "str"),
        Column("last_name", "str"),
        Column("email", "str"),
        Column("program_id", "int"),
        Column("department_id", "int"),
        Column("degree_level", "str", allowed=DEGREE_LEVELS),
        Column("entry_year", "int", min=1950, max=2100),
        Column("status", "str", allowed=("Active", "Graduated", "Leave", "Withdrawn")),
        Column("study_load", "str", allowed=("Full-Time", "Part-Time")),
        Column("cumulative_gpa", "float", min=0, max=4),
        Column("credits_completed", "int", min=0),
    ),
    unique=(("student_number",), ("email",)),
    fks=(ForeignKey("program_id", "program"), ForeignKey("department_id", "department")),
)

INSTRUCTORS = TableSpec(
    name="instructor", sheet="Instructors", target="core.instructors", pk="instructor_id",
    columns=(
        Column("instructor_id", "int", min=1),
        Column("department_id", "int"),
        Column("faculty_number", "str"),
        Column("first_name", "str"),
        Column("last_name", "str"),
        Column("email", "str"),
        Column("rank", "str", allowed=("Lecturer", "Assistant Professor", "Associate Professor", "Professor")),
        Column("status", "str", allowed=("Active", "Sabbatical", "Inactive")),
    ),
    unique=(("faculty_number",), ("email",)),
    fks=(ForeignKey("department_id", "department"),),
)

COURSES = TableSpec(
    name="course", sheet="Courses", target="core.courses", pk="course_id",
    columns=(
        Column("course_id", "int", min=1),
        Column("department_id", "int"),
        Column("subject_code", "str"),
        Column("course_number", "int", min=0),
        Column("course_title", "str"),
        Column("credits", "int", min=1),
        Column("course_level", "str", allowed=("Undergraduate", "Graduate")),
        Column("course_type", "str", allowed=("Lecture", "Lecture/Lab", "Seminar", "Lab")),
        Column("status", "str", allowed=("Active", "Inactive")),
    ),
    unique=(("subject_code", "course_number"),),
    fks=(ForeignKey("department_id", "department"),),
)

SECTIONS = TableSpec(
    name="section", sheet="Course_Sections", target="core.sections", pk="section_id",
    columns=(
        Column("section_id", "int", min=1),
        Column("course_id", "int"),
        Column("term_id", "int"),
        Column("section_code", "str"),
        Column("instructor_id", "int"),
        Column("capacity", "int", min=1),
        Column("meeting_pattern", "str"),
        Column("room", "str"),
        Column("delivery_mode", "str", allowed=("In Person", "Online", "Hybrid")),
        Column("status", "str", allowed=("Open", "Closed", "Completed", "Cancelled")),
    ),
    fks=(ForeignKey("course_id", "course"), ForeignKey("term_id", "term"),
         ForeignKey("instructor_id", "instructor")),
)

ENROLLMENTS = TableSpec(
    name="enrollment", sheet="Enrollments", target="core.enrollments", pk="enrollment_id",
    columns=(
        Column("enrollment_id", "int", min=1),
        Column("student_id", "int"),
        Column("section_id", "int"),
        Column("term_id", "int"),
        Column("enrollment_status", "str", allowed=("Enrolled", "Completed", "Dropped", "Waitlisted")),
        Column("enrolled_at", "datetime"),
        Column("final_grade", "str", required=False, allowed=GRADES),
        Column("final_score", "float", required=False, min=0, max=100),
        Column("enrollment_type", "str", allowed=("Regular", "Repeat", "Audit")),
    ),
    unique=(("student_id", "section_id"),),
    fks=(ForeignKey("student_id", "student"), ForeignKey("section_id", "section"),
         ForeignKey("term_id", "term")),
)

STUDENT_ACTIVITY = TableSpec(
    name="student_activity", sheet="Student_Activity", target="core.student_activity", pk="activity_id",
    columns=(
        # Ids from 1,000,000,000 up belong to events synced from the LMS (migration 0005).
        Column("activity_id", "int", min=1, max=999_999_999),
        Column("student_id", "int"),
        Column("section_id", "int"),
        Column("event_at", "datetime"),
        Column("activity_type", "str", allowed=("LMS_LOGIN", "CONTENT_VIEW", "ASSIGNMENT_SUBMIT",
                                                 "QUIZ_ATTEMPT", "CLASS_ATTENDANCE")),
        Column("result", "str", allowed=("SUCCESS", "FAILURE", "ABSENT")),
        Column("duration_minutes", "int", min=0),
    ),
    fks=(ForeignKey("student_id", "student"), ForeignKey("section_id", "section")),
    derived=("source",),
)

INTEGRATION_EVENTS = TableSpec(
    name="integration_event", sheet="Integration_Events", target="integration.events",
    pk="integration_event_id",
    columns=(
        Column("integration_event_id", "int", min=1),
        Column("target_system", "str"),
        Column("event_type", "str"),
        Column("idempotency_key", "str"),
        Column("attempt_number", "int", min=1),
        Column("result", "str", allowed=("SUCCESS", "RETRYING", "FAILURE")),
        Column("http_status", "int", required=False, min=100, max=599),
        Column("requested_at", "datetime"),
        Column("completed_at", "datetime", required=False),
        Column("error_message", "str", required=False),
    ),
    unique=(("idempotency_key", "attempt_number"),),
    derived=("source",),
)

# Parents before children: foreign keys are checked against rows already accepted.
TABLES: dict[str, TableSpec] = {
    t.name: t
    for t in (DEPARTMENTS, PROGRAMS, TERMS, STUDENTS, INSTRUCTORS, COURSES, SECTIONS,
              ENROLLMENTS, STUDENT_ACTIVITY, INTEGRATION_EVENTS)
}
