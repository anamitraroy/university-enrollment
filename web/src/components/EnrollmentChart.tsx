import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  Rectangle,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  type TooltipProps,
} from "recharts";
import { fmtInt, fmtPct, termStatusLabel } from "../lib/format";
import { useChartTheme } from "../lib/useChartTheme";
import type { TermStatus } from "../api/types";

export interface ChartDatum {
  label: string;           // term name, the x category
  termStatus: TermStatus;
  primary: number;         // bottom segment (seats taken)
  secondary: number;       // top segment (waitlisted)
  reference: number | null; // capacity line; null breaks the line (not offered)
  offered: boolean;
  fillRate?: number | null;
}

interface Props {
  data: ChartDatum[];
  primaryLabel: string;
  secondaryLabel: string;
  referenceLabel?: string;   // omit to hide the reference line
  title: string;
  description: string;
}

const RADIUS: [number, number, number, number] = [4, 4, 0, 0];

export function EnrollmentChart({ data, primaryLabel, secondaryLabel, referenceLabel, title, description }: Props) {
  const theme = useChartTheme();
  const byLabel = new Map(data.map((d) => [d.label, d]));

  return (
    <figure className="card" style={{ margin: 0 }} aria-label={title}>
      <div className="section-head" style={{ marginBottom: 4 }}>
        <h2>{title}</h2>
        <div className="legend" aria-hidden="true">
          <span><i className="swatch" style={{ background: theme.series1 }} />{primaryLabel}</span>
          <span><i className="swatch" style={{ background: theme.series2 }} />{secondaryLabel}</span>
          {referenceLabel && (
            <span><i className="swatch-line" style={{ background: theme.reference }} />{referenceLabel}</span>
          )}
        </div>
      </div>
      <figcaption className="muted" style={{ marginBottom: 12 }}>{description}</figcaption>

      <div style={{ width: "100%", height: 280 }}>
        <ResponsiveContainer>
          <ComposedChart data={data} margin={{ top: 8, right: 8, bottom: 8, left: 0 }}>
            <CartesianGrid vertical={false} stroke={theme.grid} />
            <XAxis
              dataKey="label"
              interval={0}
              tickLine={false}
              axisLine={{ stroke: theme.axis }}
              height={40}
              tick={({ x, y, payload }: { x: number; y: number; payload: { value: string } }) => {
                const d = byLabel.get(payload.value);
                const status = d && d.termStatus !== "Closed" ? termStatusLabel[d.termStatus] : null;
                return (
                  <g transform={`translate(${x},${y})`}>
                    <text dy={14} textAnchor="middle" fill={theme.muted} fontSize={12}>{payload.value}</text>
                    {status && (
                      <text dy={29} textAnchor="middle" fill={theme.muted} fontSize={11}>{status}</text>
                    )}
                  </g>
                );
              }}
            />
            <YAxis
              allowDecimals={false}
              tickLine={false}
              axisLine={false}
              width={44}
              tick={{ fill: theme.muted, fontSize: 12 }}
            />
            <Tooltip
              cursor={{ fill: theme.grid, opacity: 0.5 }}
              content={(props: TooltipProps<number, string>) => (
                <ChartTooltip {...props} labels={{ primaryLabel, secondaryLabel, referenceLabel }} />
              )}
            />
            <Bar
              dataKey="primary"
              name={primaryLabel}
              stackId="demand"
              fill={theme.series1}
              maxBarSize={24}
              isAnimationActive={false}
              // Round the top only when nothing is stacked above this segment.
              // eslint-disable-next-line @typescript-eslint/no-explicit-any
              shape={(props: any) => (
                <Rectangle {...props} radius={props.payload.secondary > 0 ? 0 : RADIUS} />
              )}
            />
            <Bar
              dataKey="secondary"
              name={secondaryLabel}
              stackId="demand"
              fill={theme.series2}
              maxBarSize={24}
              radius={RADIUS}
              isAnimationActive={false}
            />
            {referenceLabel && (
              <Line
                dataKey="reference"
                name={referenceLabel}
                type="linear"
                stroke={theme.reference}
                strokeWidth={2}
                dot={{ r: 4, fill: theme.reference, stroke: theme.surface, strokeWidth: 2 }}
                activeDot={{ r: 5, fill: theme.reference, stroke: theme.surface, strokeWidth: 2 }}
                connectNulls={false}
                isAnimationActive={false}
              />
            )}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </figure>
  );
}

function ChartTooltip({
  active,
  payload,
  labels,
}: TooltipProps<number, string> & {
  labels: { primaryLabel: string; secondaryLabel: string; referenceLabel?: string };
}) {
  if (!active || !payload?.length) return null;
  const d = payload[0].payload as ChartDatum;
  return (
    <div className="chart-tooltip">
      <div className="t-title">
        {d.label}
        {d.termStatus !== "Closed" && <span className="muted"> · {termStatusLabel[d.termStatus]}</span>}
      </div>
      {!d.offered ? (
        <div className="muted">Not offered this term</div>
      ) : (
        <>
          <div className="t-row"><span>{labels.primaryLabel}</span><span>{fmtInt(d.primary)}</span></div>
          <div className="t-row"><span>{labels.secondaryLabel}</span><span>{fmtInt(d.secondary)}</span></div>
          {labels.referenceLabel && d.reference !== null && (
            <div className="t-row"><span>{labels.referenceLabel}</span><span>{fmtInt(d.reference)}</span></div>
          )}
          {d.fillRate !== undefined && (
            <div className="t-row"><span>Fill rate</span><span>{fmtPct(d.fillRate)}</span></div>
          )}
        </>
      )}
    </div>
  );
}
