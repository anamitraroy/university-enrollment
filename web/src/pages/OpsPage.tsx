import { Fragment, useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { LoadBatch, OpsSummary, QualityRule } from "../api/types";
import { StatTile } from "../components/StatTile";
import { EmptyState, ErrorState, LoadingBlock } from "../components/States";
import { fmtAge, fmtInt, fmtPct } from "../lib/format";

const REFRESH_MS = 10_000;
const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : "–");

function age(seconds: number | null): string {
  if (seconds == null) return "none waiting";
  if (seconds < 90) return `${Math.round(seconds)} s`;
  if (seconds < 5400) return `${Math.round(seconds / 60)} min`;
  return `${(seconds / 3600).toFixed(1)} h`;
}

export function OpsPage() {
  const summary = useQuery({ queryKey: ["ops", "summary"], queryFn: api.opsSummary, refetchInterval: REFRESH_MS });
  const loads = useQuery({ queryKey: ["ops", "loads"], queryFn: () => api.opsLoads(10), refetchInterval: REFRESH_MS });

  useEffect(() => {
    document.title = "Ops · Enrollment Insights";
  }, []);

  return (
    <>
      <header className="entity-head">
        <h1>Operations</h1>
        <p className="subtle" style={{ margin: 0 }}>
          Health of the data pipeline, the forecast and the SIS integration. Refreshes every 10 seconds. The same
          numbers are exported to Prometheus at <code>/metrics</code> on the API.
        </p>
      </header>
      {summary.isPending && <LoadingBlock label="Loading status" rows={4} />}
      {summary.isError && <ErrorState error={summary.error} />}
      {summary.isSuccess && <Headline s={summary.data} />}
      {summary.isSuccess && <QualityRules rules={summary.data.data_quality.rules} />}
      <section className="section card" aria-labelledby="loads-h">
        <div className="section-head"><h2 id="loads-h">Recent loads</h2></div>
        {loads.isPending && <LoadingBlock label="Loading load history" />}
        {loads.isError && <ErrorState error={loads.error} />}
        {loads.isSuccess && <Loads rows={loads.data} />}
      </section>
    </>
  );
}

function Headline({ s }: { s: OpsSummary }) {
  const last = s.etl.last_batch;
  const ob = s.outbox.by_status;
  const waiting = ob.pending + ob.in_flight;
  const attempts = Object.values(s.integration.attempts_24h).reduce((a, b) => a + b, 0);
  const successes = s.integration.attempts_24h.SUCCESS ?? 0;
  return (
    <section className="section tiles" aria-label="System status">
      <StatTile
        label="Last data load"
        value={last ? (last.status === "succeeded" ? "Succeeded" : last.status === "failed" ? "Failed" : "Running") : "Never"}
        sub={last ? `${when(last.finished_at ?? last.started_at)} · ${fmtInt(last.rows_read)} rows, ${fmtInt(last.rows_rejected)} rejected` : undefined}
      />
      <StatTile
        label="Data quality (latest load)"
        value={fmtInt(s.data_quality.flagged + s.data_quality.corrected + s.data_quality.rejected)}
        sub={`${fmtInt(s.data_quality.flagged)} flagged · ${fmtInt(s.data_quality.corrected)} corrected · ${fmtInt(s.data_quality.rejected)} rejected`}
      />
      <StatTile
        label="SIS deliveries waiting"
        value={fmtInt(waiting)}
        sub={<>oldest {age(s.outbox.oldest_undelivered_age_s)} · {fmtInt(ob.failed)} failed{" "}
          {ob.failed > 0 && <Link to="/integrations">review</Link>}</>}
      />
      <StatTile
        label="SIS delivery attempts, 24 h"
        value={fmtInt(attempts)}
        sub={attempts ? `${fmtPct(successes / attempts)} succeeded first or after retry` : "No deliveries in the last day"}
      />
      <StatTile
        label="LMS activity sync"
        value={s.lms.consecutive_failures > 0 ? `${fmtInt(s.lms.consecutive_failures)} failing` : fmtAge(s.lms.last_success_age_s)}
        sub={<>{fmtInt(s.lms.received_24h)} events stored, {fmtInt(s.lms.rejected_24h)} rejected in 24 h{" "}
          <Link to="/integrations">details</Link></>}
      />
      {s.forecast && (
        <StatTile
          label={`Forecast accuracy · ${s.forecast.target_term_name}`}
          value={fmtPct(s.forecast.wape)}
          sub={`error (WAPE) in backtest, vs ${fmtPct(s.forecast.baseline_wape)} for the naive baseline`}
        />
      )}
      <StatTile
        label="Sign-ins"
        value={`${fmtInt(s.auth.active_sessions)} active`}
        sub={`${fmtInt(s.auth.failed_logins_24h)} failed in 24 h · ${fmtInt(s.auth.locked_accounts)} locked`}
      />
    </section>
  );
}

function QualityRules({ rules }: { rules: QualityRule[] }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <section className="section card" aria-labelledby="dq-rules-h">
      <div className="section-head">
        <h2 id="dq-rules-h">Data-quality rules</h2>
        <span className="muted">Latest successful load. Select a rule to see example rows.</span>
      </div>
      {rules.length === 0 ? <EmptyState>No findings.</EmptyState> : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>Rule</th><th>What it checks</th><th>Entity</th><th>Action</th><th className="num">Findings</th></tr>
            </thead>
            <tbody>
              {rules.map((r) => (
                <Fragment key={`${r.rule_code}-${r.entity}`}>
                  <tr>
                    <td>
                      <button type="button" className="linklike" aria-expanded={open === r.rule_code}
                        onClick={() => setOpen(open === r.rule_code ? null : r.rule_code)}>
                        <code>{r.rule_code}</code>
                      </button>
                    </td>
                    <td className="wrap">{r.description}</td>
                    <td>{r.entity.replace(/_/g, " ")}</td>
                    <td>
                      <span className={r.action === "rejected" ? "badge crit" : r.action === "corrected" ? "badge accent" : "badge warn"}>
                        {r.action}
                      </span>
                    </td>
                    <td className="num">{fmtInt(r.findings)}</td>
                  </tr>
                  {open === r.rule_code && (
                    <tr><td colSpan={5}><Samples rule={r.rule_code} /></td></tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

const ENTITY_LINKS: Record<string, (id: number) => string> = {
  section: (id) => `/sections/${id}`,
  course: (id) => `/courses/${id}`,
  program: (id) => `/programs/${id}`,
};

function Samples({ rule }: { rule: string }) {
  const samples = useQuery({ queryKey: ["ops", "dq", rule], queryFn: () => api.qualitySamples(rule, 10) });
  if (samples.isPending) return <LoadingBlock label="Loading examples" rows={2} />;
  if (samples.isError) return <ErrorState error={samples.error} />;
  return (
    <div className="samples">
      {samples.data.map((x) => {
        const link = x.entity_id != null ? ENTITY_LINKS[x.entity]?.(x.entity_id) : undefined;
        return (
          <div key={x.dq_issue_id} className="sample">
            <span>{x.entity.replace(/_/g, " ")} {link ? <Link to={link}>#{x.entity_id}</Link> : `#${x.entity_id ?? "–"}`}</span>
            <code className="muted">
              {Object.entries(x.details ?? {}).map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : String(v)}`).join("  ")}
            </code>
          </div>
        );
      })}
      <div className="muted">Showing up to 10 examples.</div>
    </div>
  );
}

function Loads({ rows }: { rows: LoadBatch[] }) {
  if (rows.length === 0) return <EmptyState>No loads yet.</EmptyState>;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr><th className="num">Batch</th><th>Status</th><th>Started</th><th className="num">Duration</th>
            <th className="num">Rows read</th><th className="num">Inserted</th><th className="num">Updated</th>
            <th className="num">Rejected</th><th>File</th></tr>
        </thead>
        <tbody>
          {rows.map((b) => (
            <tr key={b.load_batch_id}>
              <td className="num">{b.load_batch_id}</td>
              <td>
                <span className={b.status === "succeeded" ? "badge ok" : b.status === "failed" ? "badge crit" : "badge accent"}
                  title={b.error ?? undefined}>
                  {b.status}
                </span>
              </td>
              <td>{when(b.started_at)}</td>
              <td className="num">{b.duration_s != null ? `${Number(b.duration_s).toFixed(1)} s` : "–"}</td>
              <td className="num">{fmtInt(b.rows_read)}</td>
              <td className="num">{fmtInt(b.rows_inserted)}</td>
              <td className="num">{fmtInt(b.rows_updated)}</td>
              <td className="num">{fmtInt(b.rows_rejected)}</td>
              <td><code className="muted">{b.file_sha256_prefix}</code></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
