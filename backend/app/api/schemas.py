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


# ---------------------------------------------------------------- section drill-down

class GradeCount(Schema):
    grade: str
    n: int


class ProgramCount(Schema):
    program_id: int
    program_name: str
    n: int


class ActivitySummary(Schema):
    activity_type: str
    events: int
    students: int
    avg_minutes: int
    unsuccessful: int


class QualityFinding(Schema):
    rule_code: str
    entity: str
    action: str
    message: str
    n: int


class SectionDetail(Schema):
    section_id: int
    section_code: str
    capacity: int
    delivery_mode: str
    status: str
    meeting_pattern: str
    room: str
    enrolled: int
    completed: int
    waitlisted: int
    dropped: int
    seats_taken: int
    fill_rate: float | None
    drop_rate: float | None
    term_id: int
    term_name: str
    term_status: str
    start_date: date
    end_date: date
    course_id: int
    course_code: str
    course_title: str
    credits: int
    instructor_id: int
    instructor_name: str
    instructor_rank: str
    instructor_status: str
    instructor_department: str
    enrollment_types: dict[str, int]
    grades: list[GradeCount]
    programs: list[ProgramCount]
    activity: list[ActivitySummary]
    data_quality: list[QualityFinding]


# ---------------------------------------------------------------- trends

class TermTrend(Schema):
    term_id: int
    term_name: str
    season: str
    term_seq: int
    term_status: str
    sections: int
    courses_offered: int
    capacity: int
    seats_taken: int
    waitlisted: int
    dropped: int
    demand: int
    fill_rate: float | None
    drop_rate: float | None


class DepartmentTermPoint(Schema):
    term_id: int
    term_name: str
    term_seq: int
    term_status: str
    sections: int
    capacity: int
    seats_taken: int
    waitlisted: int
    demand: int
    fill_rate: float | None


class DepartmentTrend(Schema):
    department_id: int
    department_code: str
    department_name: str
    college_name: str
    terms: list[DepartmentTermPoint]


# ---------------------------------------------------------------- forecasts

RiskFlag = Literal["over_capacity", "under_utilized", "ok"]


class ForecastRequest(Schema):
    target_term_id: int | None = None


class ForecastRunSummary(Schema):
    forecast_run_id: int
    model_name: str
    status: Literal["running", "succeeded", "failed"]
    target_term_id: int
    target_term_name: str
    target_term_status: str
    created_by: str | None
    created_at: datetime
    finished_at: datetime | None
    error: str | None


class ForecastRow(Schema):
    entity_id: int
    code: str
    name: str
    department_name: str
    sections: int | None
    capacity: int
    current_registrations: int
    predicted: float
    lower_bound: float
    upper_bound: float
    baseline: float
    recommended_sections: int
    risk_flag: RiskFlag


class ForecastRun(ForecastRunSummary):
    params: dict
    backtest: dict | None
    courses: list[ForecastRow]
    departments: list[ForecastRow]


class CourseForecast(Schema):
    forecast_run_id: int
    model_name: str
    target_term_id: int
    target_term_name: str
    predicted: float
    lower_bound: float
    upper_bound: float
    baseline: float
    current_registrations: int
    capacity: int
    recommended_sections: int
    risk_flag: RiskFlag


# ---------------------------------------------------------------- integration

OutboxStatus = Literal["pending", "in_flight", "delivered", "failed"]


class OutboxEntry(Schema):
    outbox_id: int
    target_system: str
    event_type: str
    aggregate_type: str
    aggregate_id: str
    idempotency_key: str
    status: OutboxStatus
    attempts: int
    max_attempts: int
    next_attempt_at: datetime
    last_error: str | None
    external_reference: str | None
    request_id: str | None
    created_at: datetime
    updated_at: datetime
    delivered_at: datetime | None


class IntegrationEvent(Schema):
    integration_event_id: int
    source: Literal["dataset", "app"]
    target_system: str
    event_type: str
    idempotency_key: str
    attempt_number: int
    result: Literal["SUCCESS", "RETRYING", "FAILURE"]
    http_status: int | None
    requested_at: datetime
    completed_at: datetime | None
    error_message: str | None
    request_id: str | None
    outbox_id: int | None


class IntegrationSummary(Schema):
    source: Literal["dataset", "app"]
    target_system: str
    total: int
    success: int
    retrying: int
    failure: int
    success_rate: float | None
    avg_attempt_number: float | None


# ---------------------------------------------------------------- roster (personal data)

class RosterStudent(Schema):
    enrollment_id: int
    student_id: int
    student_number: str
    name: str
    email: str
    program_name: str
    degree_level: str
    enrollment_status: str
    enrollment_type: str
    enrolled_at: datetime
    final_grade: str | None


class SectionRoster(Schema):
    section_id: int
    masked: bool
    students: list[RosterStudent]
