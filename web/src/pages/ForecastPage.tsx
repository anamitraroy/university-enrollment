import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "../api/client";
import { DrillLink, TrailPage } from "../components/Trail";
import type { ForecastRow, ForecastRun, RiskFlag, Term } from "../api/types";
import { RiskBadge } from "../components/Badges";
import { GeneratedSummary } from "../components/GeneratedSummary";
import { PublishPanel } from "../components/PublishPanel";
import { RangeBar } from "../components/RangeBar";
import { StatTile } from "../components/StatTile";
import { EmptyState, ErrorState, LoadingBlock } from "../components/States";
import { fmtInt, fmtPct } from "../lib/format";

const MODEL_NAMES: Record<string, string> = {
  pooled_rate: "Pooled rate per section",
  seasonal_pooled_rate: "Pooled rate by season",
  shrunk_course_rate: "Course rate, shrunk to pooled",
  course_mean: "Course average",
  last_same_season: "Naive: last same-season offering",
};
const modelName = (m: string) => MODEL_NAMES[m] ?? m;

type Filter = "all" | RiskFlag;

export function ForecastPage() {
  const queryClient = useQueryClient();
  const latest = useQuery({ queryKey: ["forecast", "latest"], queryFn: () => api.latestForecast(), retry: false });
  const terms = useQuery({ queryKey: ["terms"], queryFn: api.terms });
  const run = useMutation({
    mutationFn: () => api.runForecast(),
    onSuccess: (data) => {
      queryClient.setQueryData(["forecast", "latest"], data);
      queryClient.invalidateQueries({ queryKey: ["course"] });  // course pages show their forecast
    },
  });

  useEffect(() => {
    document.title = "Forecast · Enrollment Insights";
  }, []);

  const noForecastYet = latest.isError && latest.error instanceof ApiError && latest.error.status === 404;

  return (
    <TrailPage here="Forecast" showCrumbs={false}>
      <header className="entity-head">
        <div className="section-head" style={{ marginBottom: 0 }}>
          <h1>Course demand forecast{latest.data ? ` · ${latest.data.target_term_name}` : ""}</h1>
          <button type="button" className="button" onClick={() => run.mutate()} disabled={run.isPending}>
            {run.isPending ? "Running…" : "Run new forecast"}
          </button>
        </div>
        <p className="subtle" style={{ margin: 0 }}>
          Expected final demand (seats plus waitlist) for each course scheduled next term, with an 80% range,
          checked against scheduled seats.
        </p>
        {run.isError && <ErrorState error={run.error} title="Forecast failed" />}
      </header>

      {latest.isPending && <LoadingBlock label="Loading forecast" rows={5} />}
      {noForecastYet && <EmptyState>No forecast yet. Run one to get started.</EmptyState>}
      {latest.isError && !noForecastYet && <ErrorState error={latest.error} />}
      {latest.isSuccess && <ForecastView run={latest.data} terms={terms.data ?? []} />}
    </TrailPage>
  );
}

function ForecastView({ run, terms }: { run: ForecastRun; terms: Term[] }) {
  const [filter, setFilter] = useState<Filter>("all");
  const totals = useMemo(() => {
    const sum = (k: keyof ForecastRow) => run.departments.reduce((a, d) => a + Number(d[k] ?? 0), 0);
    return {
      predicted: sum("predicted"), lower: sum("lower_bound"), upper: sum("upper_bound"),
      registered: sum("current_registrations"), capacity: sum("capacity"),
    };
  }, [run]);
  const counts = useMemo(() => {
    const c: Record<RiskFlag, number> = { over_capacity: 0, under_utilized: 0, ok: 0 };
    run.courses.forEach((r) => { c[r.risk_flag] += 1; });
    return c;
  }, [run]);
  const shown = filter === "all" ? run.courses : run.courses.filter((r) => r.risk_flag === filter);
  const seqName = (seq: number) => terms.find((t) => t.term_seq === seq)?.term_name ?? `term ${seq}`;

  return (
    <>
      <section className="section tiles" aria-label="Forecast summary">
        <StatTile label="Expected demand" value={fmtInt(Math.round(totals.predicted))}
          sub={`80% range ${fmtInt(Math.round(totals.lower))}–${fmtInt(Math.round(totals.upper))}`} />
        <StatTile label="Registered so far" value={fmtInt(totals.registered)}
          sub={`${fmtPct(totals.registered / Math.max(totals.predicted, 1))} of expected`} />
        <StatTile label="Seats scheduled" value={fmtInt(totals.capacity)}
          sub={`Forecast fills ${fmtPct(totals.predicted / Math.max(totals.capacity, 1))}`} />
        <StatTile label="Courses at risk" value={fmtInt(counts.over_capacity)}
          sub={`${fmtInt(counts.under_utilized)} under-utilized of ${fmtInt(run.courses.length)}`} />
      </section>

      <GeneratedSummary target="forecast" id={run.forecast_run_id} title="In plain English" />
      <PublishPanel runId={run.forecast_run_id} termName={run.target_term_name} />

      {run.backtest && (
        <section className="section card" aria-labelledby="method-h">
          <div className="section-head">
            <h2 id="method-h">How the model was chosen</h2>
            <span className="muted">Run #{run.forecast_run_id} · {new Date(run.created_at).toLocaleString()}</span>
          </div>
          <p className="subtle" style={{ marginTop: 0 }}>
            Each candidate was trained on the terms before each of{" "}
            {run.backtest.holdout_term_seqs.map(seqName).join(", ")} and scored on predicting it. The most
            accurate model is used. Its 80% range held the actual result{" "}
            {fmtPct(run.backtest.interval.backtest_coverage)} of the time.
          </p>
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>Model</th><th>Approach</th><th className="num">WAPE</th><th className="num">MAE</th>
                  <th className="num">Bias</th><th /></tr>
              </thead>
              <tbody>
                {run.backtest.candidates.map((c) => (
                  <tr key={c.model}>
                    <td style={{ fontWeight: c.model === run.backtest!.selected ? 600 : undefined }}>{modelName(c.model)}</td>
                    <td className="wrap muted">{c.description}</td>
                    <td className="num">{fmtPct(c.wape)}</td>
                    <td className="num">{c.mae?.toFixed(1) ?? "–"}</td>
                    <td className="num">{c.bias != null ? (c.bias > 0 ? "+" : "") + c.bias.toFixed(1) : "–"}</td>
                    <td>
                      {c.model === run.backtest!.selected && <span className="badge accent">Selected</span>}
                      {c.model === run.backtest!.baseline && <span className="badge">Baseline</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="chart-note">
            WAPE: total absolute error ÷ total actual demand. MAE: average miss per course, in students.
            Bias: average over (+) or under (−) prediction.
          </p>
        </section>
      )}

      <section className="section card" aria-labelledby="courses-h">
        <div className="section-head">
          <h2 id="courses-h">Courses</h2>
          <div className="segmented" role="group" aria-label="Filter by risk">
            {(["all", "over_capacity", "under_utilized", "ok"] as Filter[]).map((f) => (
              <button key={f} type="button" aria-pressed={filter === f} onClick={() => setFilter(f)}>
                {f === "all" ? `All ${run.courses.length}` :
                  f === "over_capacity" ? `Over capacity ${counts.over_capacity}` :
                  f === "under_utilized" ? `Under-utilized ${counts.under_utilized}` : `On track ${counts.ok}`}
              </button>
            ))}
          </div>
        </div>
        <RangeLegend />
        <ForecastTable rows={shown} linkCourses />
      </section>

      <section className="section card" aria-labelledby="depts-h">
        <div className="section-head"><h2 id="depts-h">Departments</h2></div>
        <ForecastTable rows={run.departments} />
      </section>
    </>
  );
}

function RangeLegend() {
  return (
    <div className="legend" style={{ marginBottom: 8 }} aria-hidden="true">
      <span><i className="swatch" style={{ background: "var(--series-1)", borderRadius: "50%" }} />Forecast</span>
      <span><i className="swatch" style={{ background: "var(--series-1)", opacity: 0.3 }} />80% range</span>
      <span><i className="swatch-line" style={{ background: "var(--series-2)", width: 2, height: 10 }} />Registered so far</span>
      <span><i className="swatch-line" style={{ background: "var(--chart-reference)", width: 2, height: 14 }} />Seats scheduled</span>
    </div>
  );
}

function ForecastTable({ rows, linkCourses = false }: { rows: ForecastRow[]; linkCourses?: boolean }) {
  if (rows.length === 0) return <EmptyState>Nothing in this group.</EmptyState>;
  const scaleMax = Math.max(...rows.map((r) => Math.max(r.capacity, r.upper_bound, r.current_registrations))) * 1.05;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>{linkCourses ? "Course" : "Department"}</th>
            {linkCourses && <th>Department</th>}
            <th className="num">Sections</th><th className="num">Seats</th><th className="num">Registered</th>
            <th className="num">Forecast</th><th className="num">80% range</th><th aria-label="Range chart" />
            <th className="num" title="Naive baseline: last same-season offering">Naive</th>
            <th className="num" title="Sections needed at the scheduled section size to seat the upper end of the range">
              Sections needed
            </th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.entity_id}>
              <td>
                {linkCourses ? <DrillLink to={`/courses/${r.entity_id}`}><strong>{r.code}</strong> {r.name}</DrillLink> : r.name}
              </td>
              {linkCourses && <td>{r.department_name}</td>}
              <td className="num">{r.sections ?? "–"}</td>
              <td className="num">{fmtInt(r.capacity)}</td>
              <td className="num">{fmtInt(r.current_registrations)}</td>
              <td className="num"><strong>{fmtInt(Math.round(r.predicted))}</strong></td>
              <td className="num">{fmtInt(Math.round(r.lower_bound))}–{fmtInt(Math.round(r.upper_bound))}</td>
              <td>
                <RangeBar lower={r.lower_bound} predicted={r.predicted} upper={r.upper_bound} capacity={r.capacity}
                  registered={r.current_registrations} scaleMax={scaleMax} />
              </td>
              <td className="num muted">{fmtInt(Math.round(r.baseline))}</td>
              <td className="num">
                {r.recommended_sections}
                {r.sections != null && r.recommended_sections !== r.sections && (
                  <span className="muted"> ({r.recommended_sections > r.sections ? "+" : "−"}
                    {Math.abs(r.recommended_sections - r.sections)})</span>
                )}
              </td>
              <td><RiskBadge flag={r.risk_flag} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
