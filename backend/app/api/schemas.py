"""Response and request models: the API contract.

The frontend's TypeScript types are generated from these models (`make api-types`), so a change
here is a change to `web/src/api/schema.gen.ts`, and CI fails if the two drift apart.
"""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Schema(BaseModel):
    # Responses always contain every field, so fields with defaults are still required in the
    # JSON schema (and therefore non-optional in the generated TypeScript).
    model_config = ConfigDict(from_attributes=True, json_schema_serialization_defaults_required=True)


TermStatus = Literal["Closed", "Active", "Planning"]
RunStatus = Literal["running", "succeeded", "failed"]


class Term(Schema):
    term_id: int
    term_name: str
    season: str
    term_seq: int
    start_date: date
    end_date: date
    status: TermStatus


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


class SearchTotals(Schema):
    course: int             # courses matching the query (every course for an empty query)
    program: int


class SearchResponse(Schema):
    query: str
    results: list[SearchResult]
    totals: SearchTotals    # all matches per type, beyond the limit and the type filter
    catalog: SearchTotals   # every course and program, whatever the query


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
    term_status: TermStatus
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
    term_status: TermStatus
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
    term_status: TermStatus
    active_students: int
    seats_taken: int
    waitlisted: int
    dropped: int
    demand: int
    credit_hours: int


class ProgramEnrollment(Schema):
    program_id: int
    terms: list[ProgramTermEnrollment]


class ProgramCourse(Schema):
    course_id: int
    code: str
    course_title: str
    course_level: str
    credits: int
    status: str
    department_name: str
    in_department: bool        # a course of the program's own department
    students: int              # the program's students who took it (seat or waitlist), in any term
    seats_taken: int           # their seats (Enrolled or Completed), in any term
    students_now: int          # the program's students in it in the current term


class ProgramCourses(Schema):
    program_id: int
    department_name: str
    current_term_name: str | None
    courses: list[ProgramCourse]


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
    severity: Literal["error", "warning", "info"]   # info: for review, not an error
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
    term_status: TermStatus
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
    term_status: TermStatus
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
    season: str
    term_seq: int
    term_status: TermStatus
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


class CourseTermPoint(DepartmentTermPoint):
    offered: bool
    dropped: int


class CourseTrend(Schema):
    course_id: int
    code: str
    course_title: str
    course_status: str
    course_level: str
    terms: list[CourseTermPoint]


class DepartmentCourseTrends(DepartmentTrend):
    """A department's totals per term, and each of its courses per term."""

    courses: list[CourseTrend]


# ---------------------------------------------------------------- forecasts

RiskFlag = Literal["over_capacity", "under_utilized", "ok"]


class ForecastRequest(Schema):
    target_term_id: int | None = None


class ForecastRunSummary(Schema):
    forecast_run_id: int
    model_name: str
    status: RunStatus
    target_term_id: int
    target_term_name: str
    target_term_status: TermStatus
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


class BacktestCandidate(Schema):
    model: str
    description: str
    mae: float | None
    rmse: float | None
    wape: float | None
    bias: float | None
    n: float | None


class BacktestInterval(Schema):
    level: float
    q10_per_sqrt_section: float
    q90_per_sqrt_section: float
    backtest_coverage: float


class Backtest(Schema):
    method: str
    holdout_term_seqs: list[int]
    train_term_seqs: list[int]
    selected: str
    baseline: str
    candidates: list[BacktestCandidate]
    interval: BacktestInterval


class ForecastRun(ForecastRunSummary):
    params: dict[str, float | str]
    backtest: Backtest | None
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


# ---------------------------------------------------------------- operations

class LoadBatch(Schema):
    load_batch_id: int
    source_file: str
    scope: str = Field(description="'workbook' (a full snapshot) or the one data type loaded")
    file_sha256_prefix: str
    status: RunStatus
    started_at: datetime
    finished_at: datetime | None
    duration_s: float | None
    error: str | None
    rows_read: int
    rows_rejected: int
    rows_inserted: int
    rows_updated: int


class QualityRule(Schema):
    rule_code: str
    action: Literal["rejected", "flagged", "corrected"]
    severity: Literal["error", "warning", "info"]   # info: for review, not an error
    entity: str
    findings: int
    description: str


class LoadTableStats(Schema):
    table: str
    label: str
    read: int | None
    accepted: int | None
    rejected: int | None
    inserted: int | None
    updated: int | None
    unchanged: int | None
    missing_from_source: int | None = Field(description="Stored rows not in a full workbook (reported, not deleted)")


class LoadRuleCount(Schema):
    rule_code: str
    action: str
    severity: Literal["error", "warning", "info"]   # info: for review, not an error
    entity: str
    findings: int
    carried_over: int = Field(description="Rejections carried over from an earlier load of other data")
    description: str


class LoadDetail(Schema):
    """One load (a version): its counts per table and its findings per rule."""

    batch: LoadBatch
    tables: list[LoadTableStats]
    rules: list[LoadRuleCount]


class LoadFinding(Schema):
    dq_issue_id: int
    load_batch_id: int
    rule_code: str
    entity: str
    entity_id: int | None
    action: str
    message: str
    details: dict[str, Any]
    file_row: int | None = Field(description="Row number in the uploaded file (rejected rows)")
    file_values: dict[str, Any] | None = Field(description="The row as it was in the file (rejected rows)")
    from_load_batch: int | None = Field(description="Set when the rejection was carried over from an earlier load")


class QualitySample(Schema):
    dq_issue_id: int
    entity: str
    entity_id: int | None
    action: str
    message: str
    details: dict[str, Any] | None


class OpsEtl(Schema):
    last_batch: LoadBatch | None
    last_success_batch_id: int | None
    last_success_at: datetime | None


class OpsDataQuality(Schema):
    rejected: int
    flagged: int            # includes for_review
    for_review: int         # flagged for review (severity info): who takes a course, not a value that looks wrong
    corrected: int
    rules: list[QualityRule]


class OutboxCounts(Schema):
    pending: int
    in_flight: int
    delivered: int
    failed: int


class OpsOutbox(Schema):
    by_status: OutboxCounts
    oldest_undelivered_age_s: float | None


class OpsIntegration(Schema):
    attempts: dict[str, int]
    attempts_24h: dict[str, int]


class OpsForecast(Schema):
    forecast_run_id: int
    model_name: str
    created_at: datetime
    target_term_name: str
    wape: float | None
    baseline_wape: float | None
    interval_coverage: float | None


class OpsAuth(Schema):
    active_sessions: int
    failed_logins_24h: int
    locked_accounts: int
    active_users: int
    active_api_keys: int


class LmsReject(Schema):
    reject_id: int
    external_id: str
    reason: str
    received_at: datetime


class LmsSyncState(Schema):
    """Health of the inbound LMS activity sync."""

    cursor: str | None
    last_attempt_at: datetime | None
    last_success_at: datetime | None
    last_success_age_s: float | None
    last_error: str | None
    consecutive_failures: int
    next_attempt_at: datetime
    events_received: int
    events_rejected: int
    received_24h: int
    rejected_24h: int
    stored_total: int


class LmsSyncStatus(LmsSyncState):
    recent_rejects: list[LmsReject]


class LmsSyncResult(Schema):
    status: Literal["ok", "not_due", "busy", "retrying", "failed"]
    pages: int
    received: int
    inserted: int
    duplicates: int
    rejected: int
    cursor: str | None
    has_more: bool
    error: str | None


class LmsSyncRun(Schema):
    result: LmsSyncResult
    sync: LmsSyncStatus


class IngestCounts(Schema):
    queued: int
    loading: int
    succeeded: int
    failed: int
    invalid: int
    duplicate: int


class OpsIngest(Schema):
    by_status_24h: IngestCounts
    oldest_waiting_age_s: float | None


class OpsAssistant(Schema):
    answered_24h: int
    failed_24h: int
    tokens_24h: int


class OpsSummary(Schema):
    etl: OpsEtl
    data_quality: OpsDataQuality
    outbox: OpsOutbox
    integration: OpsIntegration
    forecast: OpsForecast | None
    auth: OpsAuth
    lms: LmsSyncState
    ingest: OpsIngest
    assistant: OpsAssistant


# ---------------------------------------------------------------- auth and users

Role = Literal["admin", "analyst"]


class LoginRequest(Schema):
    email: str = Field(max_length=254)
    password: str = Field(max_length=256)


class ChangePasswordRequest(Schema):
    current_password: str = Field(max_length=256)
    new_password: str = Field(max_length=256)


class UserOut(Schema):
    user_id: int
    email: str
    full_name: str
    role: Role
    is_active: bool
    must_change_password: bool
    last_login_at: datetime | None
    created_at: datetime
    is_locked: bool = False


class Me(Schema):
    user: UserOut
    csrf_token: str


class CreateUserRequest(Schema):
    email: str = Field(max_length=254)
    full_name: str = Field(min_length=1, max_length=120)
    role: Role
    password: str = Field(max_length=256, description="Temporary password; the user must change it at first login")


class UpdateUserRequest(Schema):
    role: Role | None = None
    is_active: bool | None = None
    full_name: str | None = Field(default=None, max_length=120)


class ResetPasswordRequest(Schema):
    password: str = Field(max_length=256)


class AuditEntry(Schema):
    audit_id: int
    at: datetime
    user_id: int | None
    email: str | None
    action: str
    detail: dict
    ip: str | None
    request_id: str | None


# ---------------------------------------------------------------- API keys

ApiKeyScope = Literal["read", "write"]


class ApiKeyOut(Schema):
    api_key_id: int
    user_id: int
    owner_email: str
    name: str
    prefix: str
    scope: ApiKeyScope
    created_at: datetime
    expires_at: datetime
    last_used_at: datetime | None
    last_used_ip: str | None
    revoked_at: datetime | None
    revoked_reason: str | None
    is_active: bool


class CreateApiKeyRequest(Schema):
    name: str = Field(min_length=1, max_length=80, description="What the key is for, e.g. 'nightly export'")
    scope: ApiKeyScope = Field(default="read", description="'read' allows GET only; 'write' also allows actions")
    expires_in_days: int = Field(default=90, ge=1, le=365)


class CreatedApiKey(Schema):
    key: str = Field(description="The API key. It is shown only in this response: store it now.")
    api_key: ApiKeyOut


class WhoAmI(Schema):
    user: UserOut
    auth: Literal["session", "api_key"]
    api_key_prefix: str | None
    scope: ApiKeyScope


# ---------------------------------------------------------------- landing zone

IngestionStatus = Literal["queued", "loading", "succeeded", "failed", "invalid", "duplicate"]
DataType = Literal["workbook", "department", "program", "term", "student", "instructor", "course", "section",
                   "enrollment", "student_activity", "integration_event"]


class UploadType(Schema):
    """Something that can be uploaded: the full workbook, or one data type."""

    key: DataType
    label: str
    formats: list[str] = Field(description="Accepted file extensions")
    sheets: list[str] = Field(description="Sheet names expected (a workbook) or preferred (one data type)")
    columns: list[str] = Field(description="Required columns (one data type)")
    optional_columns: list[str]


class Ingestion(Schema):
    """A file that arrived in the landing zone, and what became of it."""

    ingestion_id: int
    blob_name: str
    etag: str
    size_bytes: int | None
    data_type: DataType
    status: IngestionStatus
    trigger: Literal["upload", "event", "scan"]
    original_name: str | None
    uploaded_by: int | None
    uploaded_by_email: str | None
    load_batch_id: int | None
    forecast_run_id: int | None
    attempts: int
    error: str | None
    received_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class Features(Schema):
    """Optional features and whether this deployment has them configured."""

    landing_zone: bool
    assistant: bool = Field(description="Configured and, for Ollama, running with the model downloaded")
    assistant_model: str | None
    assistant_provider: str | None = Field(description="ollama, openai or azure")
    assistant_status: str | None = Field(description="Why the assistant can't answer right now, if it can't")
    max_upload_mb: int


# ---------------------------------------------------------------- plain-language assistant

class AskRequest(Schema):
    question: str = Field(min_length=3, max_length=1000)


class ToolCall(Schema):
    name: str
    arguments: dict[str, Any]
    ok: bool
    summary: str = Field(description="What the tool returned, in a few words (not the data itself)")


class AskResponse(Schema):
    interaction_id: int
    question: str
    answer: str
    tools: list[ToolCall]
    model: str
    prompt_tokens: int | None
    completion_tokens: int | None
    latency_ms: int


class Interaction(Schema):
    interaction_id: int
    kind: Literal["question", "forecast_summary", "load_summary"]
    question: str | None
    answer: str | None
    status: Literal["answered", "failed"]
    error: str | None
    model: str | None
    created_at: datetime


class Summary(Schema):
    target: Literal["forecast", "load"]
    target_id: int
    summary: str | None
    summary_at: datetime | None
