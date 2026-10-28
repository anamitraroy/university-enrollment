import { useChartTheme } from "../lib/useChartTheme";

interface Props {
  lower: number;
  predicted: number;
  upper: number;
  capacity: number;
  registered: number;
  scaleMax: number;
  width?: number;
}

/**
 * Forecast range against scheduled seats, on a shared scale so rows compare at a glance:
 * band = 80% range, dot = forecast, tall tick = capacity, short tick = registered so far.
 */
export function RangeBar({ lower, predicted, upper, capacity, registered, scaleMax, width = 140 }: Props) {
  const theme = useChartTheme();
  const h = 22;
  const mid = h / 2;
  const pad = 4;
  const x = (v: number) => pad + (Math.min(v, scaleMax) / scaleMax) * (width - 2 * pad);
  return (
    <svg width={width} height={h} aria-hidden="true" style={{ display: "block" }}>
      <line x1={x(0)} x2={x(scaleMax)} y1={mid} y2={mid} stroke={theme.grid} strokeWidth={2} strokeLinecap="round" />
      <rect x={x(lower)} y={mid - 4} width={Math.max(x(upper) - x(lower), 2)} height={8} rx={4}
        fill={theme.series1} fillOpacity={0.25} />
      <line x1={x(capacity)} x2={x(capacity)} y1={2} y2={h - 2} stroke={theme.reference} strokeWidth={2} />
      <line x1={x(registered)} x2={x(registered)} y1={mid - 4} y2={mid + 4} stroke={theme.series2} strokeWidth={2} />
      <circle cx={x(predicted)} cy={mid} r={4} fill={theme.series1} stroke={theme.surface} strokeWidth={2} />
    </svg>
  );
}
