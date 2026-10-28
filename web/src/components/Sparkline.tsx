import { useChartTheme } from "../lib/useChartTheme";

interface Props {
  values: number[];
  /** Index of the point to emphasize (e.g. the current term). */
  highlight?: number;
  width?: number;
  height?: number;
  label: string;
}

/** A small trend line. Decorative support for a table: the numbers sit beside it in the row. */
export function Sparkline({ values, highlight, width = 120, height = 32, label }: Props) {
  const theme = useChartTheme();
  if (values.length === 0) return null;
  const pad = 5;
  const max = Math.max(...values, 1);
  const x = (i: number) => pad + (i * (width - 2 * pad)) / Math.max(values.length - 1, 1);
  const y = (v: number) => height - pad - (v / max) * (height - 2 * pad);
  const points = values.map((v, i) => `${x(i)},${y(v)}`).join(" ");
  return (
    <svg width={width} height={height} role="img" aria-label={label} style={{ display: "block" }}>
      <line x1={pad} x2={width - pad} y1={height - pad} y2={height - pad} stroke={theme.grid} strokeWidth={1} />
      <polyline points={points} fill="none" stroke={theme.series1} strokeWidth={2} strokeLinejoin="round"
        strokeLinecap="round" />
      {highlight !== undefined && highlight >= 0 && highlight < values.length && (
        <circle cx={x(highlight)} cy={y(values[highlight])} r={4} fill={theme.series1}
          stroke={theme.surface} strokeWidth={2} />
      )}
    </svg>
  );
}
