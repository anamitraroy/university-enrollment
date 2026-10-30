import { describe, expect, it } from "vitest";
import type { ToolCall } from "../api/types";
import { describeToolCall } from "./assistant";

const call = (name: string, args: Record<string, unknown> = {}): ToolCall =>
  ({ name, arguments: args, ok: true, summary: "" });

describe("describeToolCall", () => {
  it("links lookups to the page with the same data", () => {
    expect(describeToolCall(call("course_overview", { course_id: 7 }))).toEqual(
      { label: "Course history and forecast", href: "/courses/7" });
    expect(describeToolCall(call("program_overview", { program_id: 3 })).href).toBe("/programs/3");
    expect(describeToolCall(call("section_overview", { section_id: 12 })).href).toBe("/sections/12");
    expect(describeToolCall(call("latest_forecast", { risk_flag: "over_capacity" })).href).toBe("/forecast");
    expect(describeToolCall(call("department_trends")).href).toBe("/trends");
    expect(describeToolCall(call("data_quality")).href).toBe("/ops");
  });

  it("has no link for a search or an id the model got wrong", () => {
    expect(describeToolCall(call("search_catalog", { query: "algo" })).href).toBeNull();
    expect(describeToolCall(call("course_overview", { course_id: "7" })).href).toBeNull();
  });

  it("shows an unknown tool by its name", () => {
    expect(describeToolCall(call("drop_tables"))).toEqual({ label: "drop_tables", href: null });
  });
});
