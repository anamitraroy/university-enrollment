import type {
  CourseDetail,
  CourseEnrollment,
  CourseForecast,
  DepartmentTrend,
  ForecastRun,
  ForecastRunSummary,
  IntegrationEvent,
  IntegrationSummary,
  OutboxEntry,
  ProgramDetail,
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
  ) {
    super(message);
    this.name = "ApiError";
  }
}

type Params = Record<string, string | number | undefined>;

async function request<T>(method: "GET" | "POST", path: string, params?: Params, body?: unknown): Promise<T> {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value !== undefined && value !== "") query.set(key, String(value));
  }
  const qs = query.toString();
  const url = `/api/v1${path}${qs ? `?${qs}` : ""}`;

  let response: Response;
  try {
    response = await fetch(url, {
      method,
      headers: { Accept: "application/json", ...(body !== undefined ? { "Content-Type": "application/json" } : {}) },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Check that the API is running.", null);
  }

  const requestId = response.headers.get("X-Request-ID");
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      message = body?.error?.message ?? message;
    } catch {
      /* non-JSON error body (e.g. proxy error page) */
    }
    throw new ApiError(response.status, message, requestId);
  }
  return (await response.json()) as T;
}

const get = <T,>(path: string, params?: Params) => request<T>("GET", path, params);
const post = <T,>(path: string, body: unknown) => request<T>("POST", path, undefined, body);

export const api = {
  terms: () => get<Term[]>("/terms"),
  search: (q: string, type: SearchType, limit = 20) => get<SearchResponse>("/search", { q, type, limit }),
  course: (id: number) => get<CourseDetail>(`/courses/${id}`),
  courseEnrollment: (id: number) => get<CourseEnrollment>(`/courses/${id}/enrollment`),
  courseSections: (id: number, termId?: number) =>
    get<SectionSummary[]>(`/courses/${id}/sections`, { term_id: termId }),
  program: (id: number) => get<ProgramDetail>(`/programs/${id}`),
  programEnrollment: (id: number) => get<ProgramEnrollment>(`/programs/${id}/enrollment`),
  courseForecast: (id: number) => get<CourseForecast | null>(`/courses/${id}/forecast`),
  section: (id: number) => get<SectionDetail>(`/sections/${id}`),
  termTrends: () => get<TermTrend[]>("/trends/terms"),
  departmentTrends: () => get<DepartmentTrend[]>("/trends/departments"),
  forecastRuns: () => get<ForecastRunSummary[]>("/forecasts"),
  latestForecast: (termId?: number) => get<ForecastRun>("/forecasts/latest", { target_term_id: termId }),
  forecast: (runId: number) => get<ForecastRun>(`/forecasts/${runId}`),
  runForecast: (termId?: number) => post<ForecastRun>("/forecasts", { target_term_id: termId ?? null }),
  publishForecast: (runId: number) => post<OutboxEntry>(`/forecasts/${runId}/publish`, {}),
  publication: (runId: number) => get<OutboxEntry | null>(`/forecasts/${runId}/publication`),
  outbox: () => get<OutboxEntry[]>("/integrations/outbox"),
  retryOutbox: (outboxId: number) => post<OutboxEntry>(`/integrations/outbox/${outboxId}/retry`, {}),
  integrationEvents: (source: "app" | "dataset" | "all", outboxId?: number, limit = 100) =>
    get<IntegrationEvent[]>("/integrations/events", { source, outbox_id: outboxId, limit }),
  integrationSummary: () => get<IntegrationSummary[]>("/integrations/summary"),
};
