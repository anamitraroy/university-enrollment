import type {
  CourseDetail,
  CourseEnrollment,
  CourseForecast,
  DepartmentTrend,
  DepartmentCourseTrends,
  LoadDetail,
  LoadFinding,
  ForecastRun,
  ForecastRunSummary,
  IntegrationEvent,
  IntegrationSummary,
  LmsSyncRun,
  LmsSyncStatus,
  LmsReject,
  OutboxEntry,
  LoadBatch,
  OpsSummary,
  QualitySample,
  ApiKeyOut,
  AskResponse,
  Features,
  Ingestion,
  UploadType,
  DataType,
  Interaction,
  Summary,
  ApiKeyScope,
  AuditEntry,
  CreatedApiKey,
  Role,
  Me,
  SectionRoster,
  User,
  ProgramDetail,
  ProgramCourses,
  ProgramEnrollment,
  SearchResponse,
  SearchType,
  SectionDetail,
  SectionSummary,
  Term,
  TermTrend,
} from "./types";

/** Error carrying the API's error shape, including the request ID for troubleshooting. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly requestId: string | null,
    readonly code: string | null = null,
    readonly details: unknown = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

type Params = Record<string, string | number | undefined>;
type Method = "GET" | "POST" | "PATCH";

// The session cookie is HttpOnly (scripts cannot read it); the CSRF token comes from /auth/me or
// /auth/login and is sent back on every state-changing request.
let csrfToken: string | null = null;
let onUnauthenticated: (() => void) | null = null;

export function setCsrfToken(token: string | null) {
  csrfToken = token;
}

/** Called when any request finds the session gone (expired, revoked), so the app can show sign-in. */
export function setUnauthenticatedHandler(handler: (() => void) | null) {
  onUnauthenticated = handler;
}

async function request<T>(method: Method, path: string, params?: Params, body?: unknown): Promise<T> {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value !== undefined && value !== "") query.set(key, String(value));
  }
  const qs = query.toString();
  const url = `/api/v1${path}${qs ? `?${qs}` : ""}`;

  const headers: Record<string, string> = { Accept: "application/json" };
  const form = body instanceof FormData;   // file uploads: the browser sets the multipart boundary itself
  if (body !== undefined && !form) headers["Content-Type"] = "application/json";
  if (method !== "GET" && csrfToken) headers["X-CSRF-Token"] = csrfToken;

  let response: Response;
  try {
    response = await fetch(url, {
      method,
      headers,
      credentials: "same-origin",
      body: form ? body : body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Check that the API is running.", null);
  }

  const requestId = response.headers.get("X-Request-ID");
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    let code: string | null = null;
    let details: unknown = null;
    try {
      const err = (await response.json())?.error;
      message = err?.message ?? message;
      code = err?.code ?? null;
      details = err?.details ?? null;
    } catch {
      /* non-JSON error body: nginx's own page when the API is down or too slow */
      if (response.status === 504) message = "The server took too long to answer. Try again in a moment.";
      if (response.status === 502 || response.status === 503) message = "The API isn't reachable right now. Try again in a moment.";
    }
    if (response.status === 401 && code === "unauthenticated" && onUnauthenticated) onUnauthenticated();
    throw new ApiError(response.status, message, requestId, code, details);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

/** Download a file the API generates (e.g. an Excel export) and hand it to the browser to save. */
async function download(path: string, fallbackName: string): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`/api/v1${path}`, { credentials: "same-origin" });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Check that the API is running.", null);
  }
  if (!response.ok) {
    let message = `Download failed (${response.status})`;
    let code: string | null = null;
    try {
      const err = (await response.json())?.error;
      message = err?.message ?? message;
      code = err?.code ?? null;
    } catch {
      /* non-JSON error body */
    }
    if (response.status === 401 && code === "unauthenticated" && onUnauthenticated) onUnauthenticated();
    throw new ApiError(response.status, message, response.headers.get("X-Request-ID"), code);
  }
  const name = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") ?? "")?.[1] ?? fallbackName;
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

const get = <T,>(path: string, params?: Params) => request<T>("GET", path, params);
const post = <T,>(path: string, body: unknown) => request<T>("POST", path, undefined, body);
const patch = <T,>(path: string, body: unknown) => request<T>("PATCH", path, undefined, body);

export const api = {
  terms: () => get<Term[]>("/terms"),
  search: (q: string, type: SearchType, limit = 20) => get<SearchResponse>("/search", { q, type, limit }),
  course: (id: number) => get<CourseDetail>(`/courses/${id}`),
  courseEnrollment: (id: number) => get<CourseEnrollment>(`/courses/${id}/enrollment`),
  courseSections: (id: number, termId?: number) =>
    get<SectionSummary[]>(`/courses/${id}/sections`, { term_id: termId }),
  program: (id: number) => get<ProgramDetail>(`/programs/${id}`),
  programEnrollment: (id: number) => get<ProgramEnrollment>(`/programs/${id}/enrollment`),
  programCourses: (id: number) => get<ProgramCourses>(`/programs/${id}/courses`),
  courseForecast: (id: number) => get<CourseForecast | null>(`/courses/${id}/forecast`),
  section: (id: number) => get<SectionDetail>(`/sections/${id}`),
  termTrends: () => get<TermTrend[]>("/trends/terms"),
  departmentTrends: () => get<DepartmentTrend[]>("/trends/departments"),
  departmentCourseTrends: (id: number) => get<DepartmentCourseTrends>(`/trends/departments/${id}`),
  forecastRuns: () => get<ForecastRunSummary[]>("/forecasts"),
  latestForecast: (termId?: number) => get<ForecastRun>("/forecasts/latest", { target_term_id: termId }),
  forecast: (runId: number) => get<ForecastRun>(`/forecasts/${runId}`),
  runForecast: (termId?: number) => post<ForecastRun>("/forecasts", { target_term_id: termId ?? null }),
  publishForecast: (runId: number) => post<OutboxEntry>(`/forecasts/${runId}/publish`, {}),
  publication: (runId: number) => get<OutboxEntry | null>(`/forecasts/${runId}/publication`),
  outbox: (limit = 50, offset = 0) => get<OutboxEntry[]>("/integrations/outbox", { limit, offset }),
  retryOutbox: (outboxId: number) => post<OutboxEntry>(`/integrations/outbox/${outboxId}/retry`, {}),
  integrationEvents: (source: "app" | "dataset" | "all", outboxId?: number, limit = 100, offset = 0) =>
    get<IntegrationEvent[]>("/integrations/events", { source, outbox_id: outboxId, limit, offset }),
  integrationSummary: () => get<IntegrationSummary[]>("/integrations/summary"),
  lmsSync: () => get<LmsSyncStatus>("/integrations/lms"),
  lmsRejects: (limit = 20, offset = 0) => get<LmsReject[]>("/integrations/lms/rejects", { limit, offset }),
  runLmsSync: () => post<LmsSyncRun>("/integrations/lms/sync", {}),
  sectionStudents: (id: number) => get<SectionRoster>(`/sections/${id}/students`),

  // operations
  opsSummary: () => get<OpsSummary>("/ops/summary"),
  opsLoads: (limit = 10) => get<LoadBatch[]>("/ops/loads", { limit }),
  qualitySamples: (rule: string, limit = 25) => get<QualitySample[]>(`/ops/data-quality/${encodeURIComponent(rule)}`, { limit }),
  load: (id: number) => get<LoadDetail>(`/ops/loads/${id}`),
  loadFindings: (id: number, action?: "rejected" | "corrected" | "flagged", limit = 50) =>
    get<LoadFinding[]>(`/ops/loads/${id}/findings`, { action, limit }),
  exportLoad: (id: number, action?: "rejected") =>
    download(`/ops/loads/${id}/export${action ? `?action=${action}` : ""}`, `load-${action ?? "findings"}-batch-${id}.xlsx`),
  exportSectionQuality: (sectionId: number, rule?: string) =>
    download(`/sections/${sectionId}/data-quality/export${rule ? `?rule=${encodeURIComponent(rule)}` : ""}`,
      `section-${sectionId}-${rule ? rule.toLowerCase() : "findings"}.xlsx`),
  exportQualityRule: (rule: string) =>
    download(`/ops/data-quality/${encodeURIComponent(rule)}/export`, `data-quality-${rule.toLowerCase()}.xlsx`),

  // auth
  me: () => get<Me>("/auth/me"),
  login: (email: string, password: string) => post<Me>("/auth/login", { email, password }),
  logout: () => post<void>("/auth/logout", {}),
  changePassword: (current_password: string, new_password: string) =>
    post<Me>("/auth/change-password", { current_password, new_password }),

  // user administration (admin only)
  users: () => get<User[]>("/users"),
  createUser: (body: { email: string; full_name: string; role: Role; password: string }) => post<User>("/users", body),
  updateUser: (id: number, body: { role?: Role; is_active?: boolean; full_name?: string }) =>
    patch<User>(`/users/${id}`, body),
  resetPassword: (id: number, password: string) => post<User>(`/users/${id}/reset-password`, { password }),
  audit: (limit = 100) => get<AuditEntry[]>("/audit", { limit }),

  // optional features
  features: () => get<Features>("/features"),

  // landing zone
  ingestions: (limit = 20) => get<Ingestion[]>("/ingestions", { limit }),
  uploadTypes: () => get<UploadType[]>("/ingestions/types"),
  uploadFile: (file: File, dataType: DataType = "workbook") => {
    const form = new FormData();
    form.append("file", file);
    form.append("data_type", dataType);
    return post<Ingestion>("/ingestions", form);
  },

  // plain-language assistant
  ask: (question: string) => post<AskResponse>("/assistant/ask", { question }),
  askHistory: (limit = 10) => get<Interaction[]>("/assistant/history", { limit }),
  forecastSummary: (runId: number) => get<Summary>(`/forecasts/${runId}/summary`),
  generateForecastSummary: (runId: number) => post<Summary>(`/forecasts/${runId}/summary`, {}),
  loadSummary: (batchId: number) => get<Summary>(`/ops/loads/${batchId}/summary`),
  generateLoadSummary: (batchId: number) => post<Summary>(`/ops/loads/${batchId}/summary`, {}),

  // API keys (browser session only)
  apiKeys: (all = false) => get<ApiKeyOut[]>("/api-keys", { all: all ? "true" : undefined }),
  createApiKey: (body: { name: string; scope: ApiKeyScope; expires_in_days: number }) =>
    post<CreatedApiKey>("/api-keys", body),
  revokeApiKey: (id: number) => post<ApiKeyOut>(`/api-keys/${id}/revoke`, {}),
};
