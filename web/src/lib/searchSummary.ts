import type { SearchTotals, SearchType } from "../api/types";

const plural = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;

/** All matches for one result-type tab. */
export function totalFor(totals: SearchTotals, type: SearchType): number {
  return type === "course" ? totals.course : type === "program" ? totals.program : totals.course + totals.program;
}

/** The line above the results: how many there are in all, per type, and how many are listed. */
export function searchSummary(query: string, type: SearchType, totals: SearchTotals, shown: number): string {
  const total = totalFor(totals, type);
  const parts = type === "course" ? plural(totals.course, "course")
    : type === "program" ? plural(totals.program, "program")
    : `${plural(totals.course, "course")} and ${plural(totals.program, "program")}`;
  const head = query ? `${plural(total, "result")} for “${query}”${type === "all" && total ? `: ${parts}` : ""}`
    : `${parts} in the catalog`;
  if (shown >= total) return head;
  return `${head} · showing the ${query ? "closest" : "first"} ${shown.toLocaleString("en-US")}; type to narrow it down`;
}

/** The catalog's size, shown whatever the query. */
export function catalogLine(catalog: SearchTotals): string {
  return `The catalog has ${plural(catalog.course, "course")} and ${plural(catalog.program, "program")}.`;
}
