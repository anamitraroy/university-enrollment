import type { ToolCall } from "../api/types";

const LABELS: Record<string, string> = {
  search_catalog: "Searched the catalog",
  course_overview: "Course history and forecast",
  course_sections: "Course sections",
  section_overview: "Section details",
  program_overview: "Program history",
  term_trends: "Institution-wide trends",
  department_trends: "Department trends",
  latest_forecast: "Latest forecast",
  data_quality: "Data-quality findings",
};

/** How a tool call is shown under an answer: a label, and a link to the page with the same data. */
export function describeToolCall(t: ToolCall): { label: string; href: string | null } {
  const a = t.arguments as Record<string, unknown>;
  const id = (k: string) => (typeof a[k] === "number" ? (a[k] as number) : null);
  const href = id("course_id") != null ? `/courses/${id("course_id")}`
    : id("program_id") != null ? `/programs/${id("program_id")}`
    : id("section_id") != null ? `/sections/${id("section_id")}`
    : t.name === "latest_forecast" ? "/forecast"
    : t.name === "term_trends" || t.name === "department_trends" ? "/trends"
    : t.name === "data_quality" ? "/ops"
    : null;
  return { label: LABELS[t.name] ?? t.name, href };
}

export const EXAMPLE_QUESTIONS = [
  "Which courses are likely to be over capacity next term?",
  "How has enrollment in Computer Science changed over the last year?",
  "How full were CS 110 Algorithms sections in Fall 2026?",
  "Which data-quality problems affect the most rows?",
];
