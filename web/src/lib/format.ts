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

/** "just now", "45 s ago", "12 min ago", "3 h ago", "2 d ago"; "never" for null. */
export function fmtAge(seconds: number | null | undefined): string {
  if (seconds == null) return "never";
  const s = Math.max(0, Math.round(seconds));
  if (s < 5) return "just now";
  if (s < 60) return `${s} s ago`;
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}

export const termStatusLabel: Record<string, string> = {
  Closed: "Closed",
  Active: "In progress",
  Planning: "Registration open",
};
