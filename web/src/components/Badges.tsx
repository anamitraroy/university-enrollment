import type { OutboxStatus, RiskFlag } from "../api/types";

const RISK: Record<RiskFlag, { label: string; icon: string; className: string; title: string }> = {
  over_capacity: {
    label: "Over capacity", icon: "▲", className: "badge crit",
    title: "The upper end of the forecast range exceeds scheduled seats",
  },
  under_utilized: {
    label: "Under-utilized", icon: "▼", className: "badge warn",
    title: "Forecast is below half of scheduled seats",
  },
  ok: { label: "On track", icon: "●", className: "badge ok", title: "Forecast range fits scheduled seats" },
};

/** Status never relies on color alone: every badge carries an icon and a text label. */
export function RiskBadge({ flag }: { flag: RiskFlag }) {
  const r = RISK[flag];
  return (
    <span className={r.className} title={r.title}>
      <span aria-hidden="true" style={{ marginRight: 4, fontSize: 9 }}>{r.icon}</span>
      {r.label}
    </span>
  );
}

export const riskLabel = (flag: RiskFlag) => RISK[flag].label;

const DELIVERY: Record<OutboxStatus, { label: string; icon: string; className: string }> = {
  pending: { label: "Queued", icon: "○", className: "badge accent" },
  in_flight: { label: "Sending", icon: "↻", className: "badge accent" },
  delivered: { label: "Delivered", icon: "✓", className: "badge ok" },
  failed: { label: "Failed", icon: "✕", className: "badge crit" },
};

export function DeliveryBadge({ status }: { status: OutboxStatus }) {
  const d = DELIVERY[status];
  return (
    <span className={d.className}>
      <span aria-hidden="true" style={{ marginRight: 4 }}>{d.icon}</span>
      {d.label}
    </span>
  );
}

const RESULT: Record<string, { label: string; className: string }> = {
  SUCCESS: { label: "Success", className: "badge ok" },
  RETRYING: { label: "Retrying", className: "badge warn" },
  FAILURE: { label: "Failure", className: "badge crit" },
};

export function ResultBadge({ result }: { result: string }) {
  const r = RESULT[result] ?? { label: result, className: "badge" };
  return <span className={r.className}>{r.label}</span>;
}
