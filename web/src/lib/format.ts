const integer = new Intl.NumberFormat("en-US");
const percent = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 0 });

export const fmtInt = (n: number | null | undefined) => (n == null ? "–" : integer.format(n));
export const fmtPct = (n: number | null | undefined) => (n == null ? "–" : percent.format(n));

/** Signed relative change, e.g. "+12%" / "−8%"; null when there is no base to compare with. */
export function relativeChange(current: number, previous: number | undefined): number | null {
  if (previous === undefined || previous === 0) return null;
  return (current - previous) / previous;
}

export function fmtChange(change: number | null): string {
  if (change === null) return "–";
  const rounded = Math.round(change * 100);
  if (rounded === 0) return "0%";
  return `${rounded > 0 ? "+" : "−"}${Math.abs(rounded)}%`;
}

export const termStatusLabel: Record<string, string> = {
  Closed: "Closed",
  Active: "In progress",
  Planning: "Registration open",
};
