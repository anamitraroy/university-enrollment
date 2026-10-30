import { describe, expect, it } from "vitest";
import { currentIndex, priorSameSeason, seasonalComparisons, twoYearLabel } from "./trends";

const terms = ["Fall 2024", "Spring 2025", "Fall 2025", "Spring 2026", "Fall 2026", "Spring 2027"].map((name, i) => ({
  term_name: name, season: name.split(" ")[0], term_seq: i + 1,
  term_status: i < 4 ? "Closed" : i === 4 ? "Active" : "Planning",
}));

describe("seasonal comparisons", () => {
  it("compares the active term with the same season", () => {
    expect(currentIndex(terms)).toBe(4);
    expect(priorSameSeason(terms, 4, 2)).toEqual([2, 0]);          // Fall 2025, Fall 2024
    expect(priorSameSeason(terms, 3, 2)).toEqual([1]);             // only one earlier Spring
  });

  it("gives the change against last year and against the two-year average", () => {
    const demand = [800, 900, 1000, 950, 1080, 0];
    const { lastYear, twoYear } = seasonalComparisons(demand, terms, 4);
    expect(lastYear.base).toBe(1000);
    expect(lastYear.change).toBeCloseTo(0.08);
    expect(twoYear.base).toBe(900);                                  // (1000 + 800) / 2
    expect(twoYear.change).toBeCloseTo(0.2);
    expect(twoYear.terms).toBe("Fall 2025 and Fall 2024");
    expect(twoYearLabel(terms, 4)).toBe("Fall 2024–2025 average");
  });

  it("shows no two-year average with only one earlier year", () => {
    const { lastYear, twoYear } = seasonalComparisons([1, 2, 3, 4, 5, 6], terms, 3);
    expect(lastYear.terms).toBe("Spring 2025");
    expect(twoYear.change).toBeNull();
  });

  it("leaves out a year a course wasn't offered", () => {
    const offered = [true, true, false, true, true, true];
    const { lastYear, twoYear } = seasonalComparisons([40, 0, 0, 0, 50, 0], terms, 4, offered);
    expect(lastYear.change).toBeNull();                             // not offered in Fall 2025
    expect(twoYear.base).toBe(40);                                  // Fall 2024 only
    expect(twoYear.terms).toBe("Fall 2024");
  });
});
