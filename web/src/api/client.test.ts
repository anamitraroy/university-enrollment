// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, setCsrfToken, setUnauthenticatedHandler } from "./client";

const json = (status: number, body: unknown, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...headers } });

function stubFetch(...responses: Response[]) {
  const fetchMock = vi.fn<typeof fetch>();
  for (const r of responses) fetchMock.mockResolvedValueOnce(r);
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

const call = (mock: ReturnType<typeof stubFetch>, i = 0) => {
  const [url, init] = mock.mock.calls[i];
  return { url: String(url), init: init ?? {}, headers: (init?.headers ?? {}) as Record<string, string> };
};

beforeEach(() => {
  setCsrfToken(null);
  setUnauthenticatedHandler(null);
});

describe("api client", () => {
  it("builds the URL under /api/v1 and leaves out empty parameters", async () => {
    const f = stubFetch(json(200, { query: "cs", results: [] }));
    await api.search("cs", "all", 5);
    expect(call(f).url).toBe("/api/v1/search?q=cs&type=all&limit=5");

    const g = stubFetch(json(200, []));
    await api.courseSections(7, undefined);
    expect(call(g).url).toBe("/api/v1/courses/7/sections");
  });

  it("sends the CSRF token on writes only", async () => {
    setCsrfToken("tok-1");
    const f = stubFetch(json(200, []), json(201, { forecast_run_id: 9 }));
    await api.terms();
    await api.runForecast(4);
    expect(call(f, 0).headers["X-CSRF-Token"]).toBeUndefined();
    expect(call(f, 1).init.method).toBe("POST");
    expect(call(f, 1).headers["X-CSRF-Token"]).toBe("tok-1");
    expect(call(f, 1).headers["Content-Type"]).toBe("application/json");
    expect(JSON.parse(String(call(f, 1).init.body))).toEqual({ target_term_id: 4 });
  });

  it("turns the API's error shape into an ApiError with the request ID", async () => {
    stubFetch(json(409, { error: { code: "sync_busy", message: "A sync is already running.", details: null } },
      { "X-Request-ID": "req-42" }));
    const err = await api.runLmsSync().catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 409, code: "sync_busy", message: "A sync is already running.",
      requestId: "req-42" });
  });

  it("keeps a generic message when the error body is not JSON", async () => {
    stubFetch(new Response("<html>Internal error</html>", { status: 500 }));
    await expect(api.terms()).rejects.toMatchObject({ status: 500, message: "Request failed (500)", code: null });
  });

  it("explains a proxy's non-JSON 502, 503 and 504", async () => {
    stubFetch(new Response("<html>Bad gateway</html>", { status: 502 }));
    await expect(api.terms()).rejects.toMatchObject({ status: 502, code: null,
      message: "The API isn't reachable right now. Try again in a moment." });
    stubFetch(new Response("<html>Gateway timeout</html>", { status: 504 }));
    await expect(api.terms()).rejects.toMatchObject({ status: 504, code: null,
      message: "The server took too long to answer. Try again in a moment." });
  });

  it("reports an unreachable server as status 0", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(api.terms()).rejects.toMatchObject({ status: 0 });
  });

  it("calls the sign-in handler only when the session is gone", async () => {
    const handler = vi.fn();
    setUnauthenticatedHandler(handler);
    stubFetch(json(401, { error: { code: "invalid_credentials", message: "Email or password is incorrect" } }),
      json(401, { error: { code: "unauthenticated", message: "Sign in required" } }));
    await expect(api.login("a@b.c", "x")).rejects.toBeInstanceOf(ApiError);
    expect(handler).not.toHaveBeenCalled();     // a wrong password is not an expired session
    await expect(api.terms()).rejects.toBeInstanceOf(ApiError);
    expect(handler).toHaveBeenCalledTimes(1);
  });

  it("returns undefined for 204 No Content", async () => {
    stubFetch(new Response(null, { status: 204 }));
    await expect(api.logout()).resolves.toBeUndefined();
  });
});
