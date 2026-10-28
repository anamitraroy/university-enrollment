import type { ReactNode } from "react";
import { fmtChange } from "../lib/format";

interface StatTileProps {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  /** Relative change; colored green when up, red when down (up is good for enrollment). */
  change?: number | null;
  changeLabel?: string;
}

export function StatTile({ label, value, sub, change, changeLabel }: StatTileProps) {
  const hasChange = change !== undefined && change !== null;
  const direction = hasChange && change! > 0.005 ? "up" : hasChange && change! < -0.005 ? "down" : "flat";
  return (
    <div className="tile">
      <div className="tile-label">{label}</div>
      <div className="tile-value">{value}</div>
      {sub && <div className="tile-sub">{sub}</div>}
      {hasChange && (
        <div className="tile-sub">
          <span className={direction === "up" ? "delta-up" : direction === "down" ? "delta-down" : undefined}>
            {direction === "up" ? "▲ " : direction === "down" ? "▼ " : ""}
            {fmtChange(change!)}
          </span>{" "}
          {changeLabel}
        </div>
      )}
    </div>
  );
}
