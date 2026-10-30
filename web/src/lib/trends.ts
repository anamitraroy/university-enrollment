import { fmtChange, relativeChange } from "./format";

interface TermLike {
  term_name: string;
  season: string;
  term_seq: number;
  term_status: string;
}

/** The term the comparisons are about: the active term, else the latest. */
export function currentIndex(terms: TermLike[]): number {
  const active = terms.findIndex((t) => t.term_status === "Active");
  return active >= 0 ? active : terms.length - 1;
}

/** Indexes of up to n earlier terms of the same season, most recent first (Fall 2026 → Fall 2025, Fall 2024). */
export function priorSameSeason(terms: TermLike[], idx: number, n: number): number[] {
  const out: number[] = [];
  for (let i = idx - 1; i >= 0 && out.length < n; i--) {
    if (terms[i].season === terms[idx].season) out.push(i);
  }
  return out;
}

export interface Comparison {
  /** The value it is compared with: last year's, or the average of the last two years. */
  base: number | null;
  change: number | null;
  /** The terms behind the base, e.g. "Fall 2025" or "Fall 2025 and Fall 2024". */
  terms: string;
}

/**
 * How a value compares with the same term a year earlier, and with the same term's average over the two
 * previous years. The two-year average needs both years. With `offered` (courses), a year the course
 * wasn't offered has no demand to compare with: it is left out, and the average uses the year it ran.
 */
export function seasonalComparisons(values: number[], terms: TermLike[], idx: number,
                                    offered?: boolean[]): { lastYear: Comparison; twoYear: Comparison } {
  const prior = priorSameSeason(terms, idx, 2);
  const ran = (i: number) => offered === undefined || offered[i];
  const none: Comparison = { base: null, change: null, terms: "" };
  const last = prior[0];
  const lastYear: Comparison = last === undefined || !ran(last)
    ? none
    : { base: values[last], change: relativeChange(values[idx], values[last]), terms: terms[last].term_name };
  const years = prior.length < 2 ? [] : prior.filter(ran);
  if (years.length === 0) return { lastYear, twoYear: none };
  const avg = years.reduce((sum, i) => sum + values[i], 0) / years.length;
  return {
    lastYear,
    twoYear: { base: avg, change: relativeChange(values[idx], avg),
      terms: years.map((i) => terms[i].term_name).join(" and ") },
  };
}

/** "the Fall average of 2025 and 2024": a short label for the two-year comparison. */
export function twoYearLabel(terms: TermLike[], idx: number): string {
  const prior = priorSameSeason(terms, idx, 2);
  if (prior.length < 2) return "2-year average";
  const year = (i: number) => terms[i].term_name.split(" ").slice(-1)[0];
  return `${terms[idx].season} ${year(prior[1])}–${year(prior[0])} average`;
}

/** "+8% vs Fall 2025 · +12% vs Fall 2024–2025 average": both comparisons for a tile. */
export function comparisonText(values: number[], terms: TermLike[], idx: number): string {
  const { lastYear, twoYear } = seasonalComparisons(values, terms, idx);
  const parts: string[] = [];
  if (lastYear.base != null) parts.push(`${fmtChange(lastYear.change)} vs ${lastYear.terms}`);
  if (twoYear.base != null) parts.push(`${fmtChange(twoYear.change)} vs ${twoYearLabel(terms, idx)}`);
  return parts.join(" · ");
}
