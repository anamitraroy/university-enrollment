// Mirrors backend/app/api/schemas.py. Day 3: generate from /api/openapi.json instead.

export type TermStatus = "Closed" | "Active" | "Planning";

export interface Term {
  term_id: number;
  term_name: string;
  season: string;
  term_seq: number;
  start_date: string;
  end_date: string;
  status: TermStatus;
}

export interface Department {
  department_id: number;
  department_code: string;
  department_name: string;
  college_name: string;
}

export type SearchType = "all" | "course" | "program";

export interface SearchResult {
  type: "course" | "program";
  id: number;
  code: string;
  name: string;
  context: string;
  detail: string;
  status: string;
  score: number;
}

export interface SearchResponse {
  query: string;
  results: SearchResult[];
}

export interface CourseDetail {
  course_id: number;
  code: string;
  subject_code: string;
  course_number: number;
  course_title: string;
  credits: number;
  course_level: string;
  course_type: string;
  status: string;
  department: Department;
}

export interface TermEnrollment {
  term_id: number;
  term_name: string;
  season: string;
  term_seq: number;
  term_status: TermStatus;
  offered: boolean;
  sections: number;
  capacity: number;
  enrolled: number;
  completed: number;
  waitlisted: number;
  dropped: number;
  seats_taken: number;
  demand: number;
  fill_rate: number | null;
  drop_rate: number | null;
}

export interface CourseEnrollment {
  course_id: number;
  terms: TermEnrollment[];
}

export interface SectionSummary {
  section_id: number;
  section_code: string;
  term_id: number;
  term_name: string;
  term_status: TermStatus;
  instructor_name: string;
  delivery_mode: string;
  meeting_pattern: string;
  status: string;
  capacity: number;
  seats_taken: number;
  waitlisted: number;
  dropped: number;
  fill_rate: number | null;
}

export interface ProgramDetail {
  program_id: number;
  program_code: string;
  program_name: string;
  degree_level: string;
  required_credits: number;
  status: string;
  department: Department;
  students_by_status: Record<string, number>;
}

export interface ProgramTermEnrollment {
  term_id: number;
  term_name: string;
  season: string;
  term_seq: number;
  term_status: TermStatus;
  active_students: number;
  seats_taken: number;
  waitlisted: number;
  dropped: number;
  demand: number;
  credit_hours: number;
}

export interface ProgramEnrollment {
  program_id: number;
  terms: ProgramTermEnrollment[];
}

// ---------------------------------------------------------------- section drill-down

export interface SectionDetail {
  section_id: number;
  section_code: string;
  capacity: number;
  delivery_mode: string;
  status: string;
  meeting_pattern: string;
  room: string;
  enrolled: number;
  completed: number;
  waitlisted: number;
  dropped: number;
  seats_taken: number;
  fill_rate: number | null;
  drop_rate: number | null;
  term_id: number;
  term_name: string;
  term_status: TermStatus;
  start_date: string;
  end_date: string;
  course_id: number;
  course_code: string;
  course_title: string;
  credits: number;
  instructor_id: number;
  instructor_name: string;
  instructor_rank: string;
  instructor_status: string;
  instructor_department: string;
  enrollment_types: Record<string, number>;
  grades: { grade: string; n: number }[];
  programs: { program_id: number; program_name: string; n: number }[];
  activity: { activity_type: string; events: number; students: number; avg_minutes: number; unsuccessful: number }[];
  data_quality: { rule_code: string; entity: string; action: string; message: string; n: number }[];
}

// ---------------------------------------------------------------- trends

export interface TermTrend {
  term_id: number;
  term_name: string;
  season: string;
  term_seq: number;
  term_status: TermStatus;
  sections: number;
  courses_offered: number;
  capacity: number;
  seats_taken: number;
  waitlisted: number;
  dropped: number;
  demand: number;
  fill_rate: number | null;
  drop_rate: number | null;
}

export interface DepartmentTermPoint {
  term_id: number;
  term_name: string;
  term_seq: number;
  term_status: TermStatus;
  sections: number;
  capacity: number;
  seats_taken: number;
  waitlisted: number;
  demand: number;
  fill_rate: number | null;
}

export interface DepartmentTrend {
  department_id: number;
  department_code: string;
  department_name: string;
  college_name: string;
  terms: DepartmentTermPoint[];
}

// ---------------------------------------------------------------- forecasts

export type RiskFlag = "over_capacity" | "under_utilized" | "ok";

export interface ForecastRunSummary {
  forecast_run_id: number;
  model_name: string;
  status: "running" | "succeeded" | "failed";
  target_term_id: number;
  target_term_name: string;
  target_term_status: TermStatus;
  created_by: string | null;
  created_at: string;
  finished_at: string | null;
  error: string | null;
}

export interface ForecastRow {
  entity_id: number;
  code: string;
  name: string;
  department_name: string;
  sections: number | null;
  capacity: number;
  current_registrations: number;
  predicted: number;
  lower_bound: number;
  upper_bound: number;
  baseline: number;
  recommended_sections: number;
  risk_flag: RiskFlag;
}

export interface BacktestCandidate {
  model: string;
  description: string;
  mae: number | null;
  rmse: number | null;
  wape: number | null;
  bias: number | null;
  n: number | null;
}

export interface Backtest {
  method: string;
  holdout_term_seqs: number[];
  train_term_seqs: number[];
  selected: string;
  baseline: string;
  candidates: BacktestCandidate[];
  interval: { level: number; q10_per_sqrt_section: number; q90_per_sqrt_section: number; backtest_coverage: number };
}

export interface ForecastRun extends ForecastRunSummary {
  params: Record<string, number | string>;
  backtest: Backtest | null;
  courses: ForecastRow[];
  departments: ForecastRow[];
}

export interface CourseForecast {
  forecast_run_id: number;
  model_name: string;
  target_term_id: number;
  target_term_name: string;
  predicted: number;
  lower_bound: number;
  upper_bound: number;
  baseline: number;
  current_registrations: number;
  capacity: number;
  recommended_sections: number;
  risk_flag: RiskFlag;
}

// ---------------------------------------------------------------- integration

export type OutboxStatus = "pending" | "in_flight" | "delivered" | "failed";

export interface OutboxEntry {
  outbox_id: number;
  target_system: string;
  event_type: string;
  aggregate_type: string;
  aggregate_id: string;
  idempotency_key: string;
  status: OutboxStatus;
  attempts: number;
  max_attempts: number;
  next_attempt_at: string;
  last_error: string | null;
  external_reference: string | null;
  request_id: string | null;
  created_at: string;
  updated_at: string;
  delivered_at: string | null;
}

export interface IntegrationEvent {
  integration_event_id: number;
  source: "dataset" | "app";
  target_system: string;
  event_type: string;
  idempotency_key: string;
  attempt_number: number;
  result: "SUCCESS" | "RETRYING" | "FAILURE";
  http_status: number | null;
  requested_at: string;
  completed_at: string | null;
  error_message: string | null;
  request_id: string | null;
  outbox_id: number | null;
}

export interface IntegrationSummary {
  source: "dataset" | "app";
  target_system: string;
  total: number;
  success: number;
  retrying: number;
  failure: number;
  success_rate: number | null;
  avg_attempt_number: number | null;
}

// ---------------------------------------------------------------- auth and users

export type Role = "admin" | "analyst";

export interface User {
  user_id: number;
  email: string;
  full_name: string;
  role: Role;
  is_active: boolean;
  must_change_password: boolean;
  last_login_at: string | null;
  created_at: string;
  is_locked: boolean;
}

export interface Me {
  user: User;
  csrf_token: string;
}

export interface AuditEntry {
  audit_id: number;
  at: string;
  user_id: number | null;
  email: string | null;
  action: string;
  detail: Record<string, unknown>;
  ip: string | null;
  request_id: string | null;
}

export interface RosterStudent {
  enrollment_id: number;
  student_id: number;
  student_number: string;
  name: string;
  email: string;
  program_name: string;
  degree_level: string;
  enrollment_status: string;
  enrollment_type: string;
  enrolled_at: string;
  final_grade: string | null;
}

export interface SectionRoster {
  section_id: number;
  masked: boolean;
  students: RosterStudent[];
}

// ---------------------------------------------------------------- operations

export interface LoadBatch {
  load_batch_id: number;
  source_file: string;
  file_sha256_prefix: string;
  status: "running" | "succeeded" | "failed";
  started_at: string;
  finished_at: string | null;
  duration_s: number | null;
  error: string | null;
  rows_read: number;
  rows_rejected: number;
  rows_inserted: number;
  rows_updated: number;
}

export interface QualityRule {
  rule_code: string;
  action: "rejected" | "flagged" | "corrected";
  severity: string;
  entity: string;
  findings: number;
  description: string;
}

export interface QualitySample {
  dq_issue_id: number;
  entity: string;
  entity_id: number | null;
  action: string;
  message: string;
  details: Record<string, unknown>;
}

export interface OpsSummary {
  etl: {
    last_batch: LoadBatch | null;
    last_success_batch_id: number | null;
    last_success_at: string | null;
  };
  data_quality: { rejected: number; flagged: number; corrected: number; rules: QualityRule[] };
  outbox: {
    by_status: Record<"pending" | "in_flight" | "delivered" | "failed", number>;
    oldest_undelivered_age_s: number | null;
  };
  integration: { attempts: Record<string, number>; attempts_24h: Record<string, number> };
  forecast: {
    forecast_run_id: number;
    model_name: string;
    created_at: string;
    target_term_name: string;
    wape: number | null;
    baseline_wape: number | null;
    interval_coverage: number | null;
  } | null;
  auth: { active_sessions: number; failed_logins_24h: number; locked_accounts: number; active_users: number };
}
