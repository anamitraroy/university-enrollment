import { fmtChange } from "../lib/format";
import type { Comparison } from "../lib/trends";

/** A relative change as a signed percentage, with an arrow-free color cue and the comparison in its title. */
export function Change({ c, label }: { c: Comparison; label: string }) {
  const { change } = c;
  const cls = change == null ? undefined : change > 0.005 ? "delta-up" : change < -0.005 ? "delta-down" : undefined;
  const title = c.base == null ? `No ${label} to compare with` : `vs ${c.terms}: ${Math.round(c.base).toLocaleString()}`;
  return <span className={cls} title={title}>{fmtChange(change)}</span>;
}
