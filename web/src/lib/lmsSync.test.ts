import { describe, expect, it } from "vitest";
import type { LmsSyncResult } from "../api/types";
import { describeSyncResult } from "./lmsSync";

const base: LmsSyncResult = {
  status: "ok", pages: 1, received: 0, inserted: 0, duplicates: 0, rejected: 0, cursor: "c1", has_more: false,
  error: null,
};

describe("describeSyncResult", () => {
  it("says when there was nothing new", () => {
    expect(describeSyncResult(base)).toBe("Already up to date: the LMS had no new events.");
  });

  it("summarizes stored, duplicate and rejected events", () => {
    expect(describeSyncResult({ ...base, pages: 3, received: 1203, inserted: 1190, duplicates: 1, rejected: 12 }))
      .toBe("Fetched 1,203 events in 3 pages: 1,190 stored, 1 already had, 12 rejected.");
  });

  it("mentions a remaining backlog", () => {
    expect(describeSyncResult({ ...base, pages: 5, received: 1000, inserted: 1000, has_more: true }))
      .toMatch(/More are waiting; the next run continues\.$/);
  });

  it("explains failures", () => {
    expect(describeSyncResult({ ...base, status: "retrying", error: "HTTP 503: injected failure (503)" }))
      .toBe("The LMS did not answer successfully (HTTP 503: injected failure (503)); the sync will retry with backoff.");
  });
});
