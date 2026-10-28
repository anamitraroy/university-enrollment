import type {
  CourseDetail,
  CourseEnrollment,
  ProgramDetail,
  ProgramEnrollment,
  SearchResponse,
  SearchType,
  SectionSummary,
  Term,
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

async function get<T>(path: string, params?: Record<string, string | number | undefined>): Promise<T> {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value !== undefined && value !== "") query.set(key, String(value));
  }
  const qs = query.toString();
  const url = `/api/v1${path}${qs ? `?${qs}` : ""}`;

  let response: Response;
  try {
    response = await fetch(url, { headers: { Accept: "application/json" } });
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

export const api = {
  terms: () => get<Term[]>("/terms"),
  search: (q: string, type: SearchType, limit = 20) => get<SearchResponse>("/search", { q, type, limit }),
  course: (id: number) => get<CourseDetail>(`/courses/${id}`),
  courseEnrollment: (id: number) => get<CourseEnrollment>(`/courses/${id}/enrollment`),
  courseSections: (id: number, termId?: number) =>
    get<SectionSummary[]>(`/courses/${id}/sections`, { term_id: termId }),
  program: (id: number) => get<ProgramDetail>(`/programs/${id}`),
  programEnrollment: (id: number) => get<ProgramEnrollment>(`/programs/${id}/enrollment`),
};
