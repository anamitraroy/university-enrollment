import { describe, expect, it } from "vitest";
import { catalogLine, searchSummary, totalFor } from "./searchSummary";

const totals = { course: 120, program: 15 };

describe("search summary", () => {
  it("counts each tab", () => {
    expect([totalFor(totals, "all"), totalFor(totals, "course"), totalFor(totals, "program")]).toEqual([135, 120, 15]);
  });

  it("gives catalog totals when browsing, and says when only some are listed", () => {
    expect(searchSummary("", "all", totals, 30))
      .toBe("120 courses and 15 programs in the catalog · showing the first 30; type to narrow it down");
    expect(searchSummary("", "program", totals, 15)).toBe("15 programs in the catalog");
  });

  it("gives all matches of a search, per type on the All tab", () => {
    expect(searchSummary("data", "all", { course: 1, program: 2 }, 3)).toBe("3 results for “data”: 1 course and 2 programs");
    expect(searchSummary("data", "course", { course: 40, program: 2 }, 30))
      .toBe("40 results for “data” · showing the closest 30; type to narrow it down");
    expect(searchSummary("zzz", "all", { course: 0, program: 0 }, 0)).toBe("0 results for “zzz”");
  });

  it("states the catalog's size", () => {
    expect(catalogLine({ course: 80, program: 1 })).toBe("The catalog has 80 courses and 1 program.");
  });
});
