import { describe, expect, it } from "vitest";
import { fmtAge, fmtChange, fmtInt, fmtPct, relativeChange } from "./format";

describe("number formatting", () => {
  it("formats integers and percentages, with a dash for missing values", () => {
    expect(fmtInt(1234567)).toBe("1,234,567");
    expect(fmtPct(0.166)).toBe("17%");
    expect(fmtInt(null)).toBe("–");
    expect(fmtPct(undefined)).toBe("–");
  });

  it("computes relative change only when there is a base", () => {
    expect(relativeChange(110, 100)).toBeCloseTo(0.1);
    expect(relativeChange(5, 0)).toBeNull();
    expect(relativeChange(5, undefined)).toBeNull();
  });

  it("signs changes with a real minus and shows 0% for rounding noise", () => {
    expect(fmtChange(0.123)).toBe("+12%");
    expect(fmtChange(-0.08)).toBe("−8%");
    expect(fmtChange(0.004)).toBe("0%");
    expect(fmtChange(null)).toBe("–");
  });
});

describe("fmtAge", () => {
  it.each([
    [null, "never"],
    [2, "just now"],
    [45, "45 s ago"],
    [125, "2 min ago"],
    [3 * 3600 + 5, "3 h ago"],
    [2 * 86400, "2 d ago"],
    [-3, "just now"],
  ])("%s seconds -> %s", (seconds, expected) => {
    expect(fmtAge(seconds)).toBe(expected);
  });
});
