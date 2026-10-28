from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class Schema(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Term(Schema):
    term_id: int
    term_name: str
    season: str
    term_seq: int
    start_date: date
    end_date: date
    status: Literal["Closed", "Active", "Planning"]


class Department(Schema):
    department_id: int
    department_code: str
    department_name: str
    college_name: str


class SearchResult(Schema):
    type: Literal["course", "program"]
    id: int
    code: str
    name: str
    context: str            # department name
    detail: str             # level / degree, shown as a secondary line
    status: str
    score: float


class SearchResponse(Schema):
    query: str
    results: list[SearchResult]


class CourseDetail(Schema):
    course_id: int
    code: str
    subject_code: str
    course_number: int
    course_title: str
    credits: int
    course_level: str
    course_type: str
    status: str
    department: Department


class TermEnrollment(Schema):
    """One term of a course's enrollment. Terms the course was not offered in have offered=false
    and zero counts, so charts keep a continuous term axis."""

    term_id: int
    term_name: str
    season: str
    term_seq: int
    term_status: str
    offered: bool
    sections: int
    capacity: int
    enrolled: int
    completed: int
    waitlisted: int
    dropped: int
    seats_taken: int
    demand: int
    fill_rate: float | None
    drop_rate: float | None


class CourseEnrollment(Schema):
    course_id: int
    terms: list[TermEnrollment]


class SectionSummary(Schema):
    section_id: int
    section_code: str
    term_id: int
    term_name: str
    term_status: str
    instructor_name: str
    delivery_mode: str
    meeting_pattern: str
    status: str
    capacity: int
    seats_taken: int
    waitlisted: int
    dropped: int
    fill_rate: float | None


class ProgramDetail(Schema):
    program_id: int
    program_code: str
    program_name: str
    degree_level: str
    required_credits: int
    status: str
    department: Department
    students_by_status: dict[str, int]


class ProgramTermEnrollment(Schema):
    term_id: int
    term_name: str
    season: str
    term_seq: int
    term_status: str
    active_students: int
    seats_taken: int
    waitlisted: int
    dropped: int
    demand: int
    credit_hours: int


class ProgramEnrollment(Schema):
    program_id: int
    terms: list[ProgramTermEnrollment]


class Health(Schema):
    status: Literal["ok"]


class Readiness(Schema):
    status: Literal["ready", "not_ready"]
    database: Literal["ok", "unreachable"]
    last_load_batch_id: int | None = None
    last_load_finished_at: datetime | None = None
