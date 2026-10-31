import { Fragment, useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { LoadBatch, OpsSummary, QualityRule } from "../api/types";
import { StatTile } from "../components/StatTile";
import { EmptyState, ErrorState, LoadingBlock } from "../components/States";
import { fmtAge, fmtInt, fmtPct } from "../lib/format";
import { DataUploads } from "../components/DataUploads";
import { dataTypeLabel } from "../lib/ingestions";
import { GeneratedSummary } from "../components/GeneratedSummary";
import { useAuth } from "../auth/AuthContext";
import { DrillLink, TrailPage } from "../components/Trail";

const REFRESH_MS = 10_000;
const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : "–");

function age(seconds: number | null): string {
  if (seconds == null) return "none waiting";
  if (seconds < 90) return `${Math.round(seconds)} s`;
  if (seconds < 5400) return `${Math.round(seconds / 60)} min`;
  return `${(seconds / 3600).toFixed(1)} h`;
}

export function OpsPage() {
  const { isAdmin } = useAuth();
  const summary = useQuery({ queryKey: ["ops", "summary"], queryFn: api.opsSummary, refetchInterval: REFRESH_MS });
  const loads = useQuery({ queryKey: ["ops", "loads"], queryFn: () => api.opsLoads(10), refetchInterval: REFRESH_MS });

  useEffect(() => {
    document.title = "Operations · Enrollment Insights";
  }, []);

  return (
    <TrailPage here="Operations" showCrumbs={false}>
      <header className="entity-head">
        <h1>Operations</h1>
        <p className="subtle" style={{ margin: 0 }}>
          Health of the data pipeline and landing zone, the forecast and the integrations. Refreshes every 10 seconds. The same
          numbers are exported to Prometheus at <code>/metrics</code> on the API.
        </p>
      </header>
      {summary.isPending && <LoadingBlock label="Loading status" rows={4} />}
      {summary.isError && <ErrorState error={summary.error} />}
      {summary.isSuccess && <Headline s={summary.data} />}
      {summary.isSuccess && summary.data.etl.last_success_batch_id != null && (
        <GeneratedSummary target="load" id={summary.data.etl.last_success_batch_id}
          title={`Latest load in plain English · batch ${summary.data.etl.last_success_batch_id}`} />
      )}
      <DataUploads isAdmin={isAdmin} />
      {summary.isSuccess && <QualityRules rules={summary.data.data_quality.rules} />}
      <section className="section card" aria-labelledby="loads-h">
        <div className="section-head"><h2 id="loads-h">Recent loads</h2></div>
        {loads.isPending && <LoadingBlock label="Loading load history" />}
        {loads.isError && <ErrorState error={loads.error} />}
        {loads.isSuccess && <Loads rows={loads.data} />}
      </section>
    </TrailPage>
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
        value={last ? LOAD_STATUS[last.status] : "Never"}
        sub={last ? `${when(last.finished_at ?? last.started_at)} · ${fmtInt(last.rows_read)} rows, ${fmtInt(last.rows_rejected)} rejected` : undefined}
      />
      <StatTile
        label="Data quality (latest load)"
        value={fmtInt(s.data_quality.flagged + s.data_quality.corrected + s.data_quality.rejected)}
        sub={`${fmtInt(s.data_quality.flagged - s.data_quality.for_review)} flagged · ${fmtInt(s.data_quality.for_review)} for review · ${fmtInt(s.data_quality.corrected)} corrected · ${fmtInt(s.data_quality.rejected)} rejected`}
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
  const { isAdmin } = useAuth();
  return (
    <section className="section card" aria-labelledby="dq-rules-h">
      <div className="section-head">
        <h2 id="dq-rules-h">Data-quality rules</h2>
        <span className="muted">Latest successful load</span>
      </div>
      <p className="muted" style={{ marginTop: 0 }}>
        Every load checks each row against these rules. <strong>Rejected</strong> rows could not be stored safely
        and were left out. <strong>Corrected</strong> rows were stored with an unambiguous fix (the original stays
        in the load's raw copy). <strong>Flagged</strong> rows are real records with odd values: they are stored
        as they are, and the pages and the forecast take them into account. <strong>For review</strong> rules,
        listed last, are not errors: they find records worth a look, such as students taking a course in another
        college or at another level of study, a waitlist next to free seats, or a part-time student with a full
        load. Counts are findings, so a row that
        breaks two rules counts twice. Most findings here are deliberate inconsistencies in the synthetic
        dataset, such as activity timestamped outside its term. Expand a rule for examples, or download every
        record it found as an Excel sheet{isAdmin ? "" : " (student names, emails and numbers are masked)"}.
      </p>
      {rules.length === 0 ? <EmptyState>No findings.</EmptyState> : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th aria-label="Expand" style={{ width: 28 }} /><th>Rule</th><th>What it checks</th><th>Entity</th>
                <th>Action</th><th className="num">Findings</th><th>Records</th></tr>
            </thead>
            <tbody>
              {rules.map((r) => (
                <RuleRow key={`${r.rule_code}-${r.entity}`} rule={r} open={open === r.rule_code}
                  toggle={() => setOpen(open === r.rule_code ? null : r.rule_code)} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function RuleRow({ rule: r, open, toggle }: { rule: QualityRule; open: boolean; toggle: () => void }) {
  const exporting = useMutation({ mutationFn: () => api.exportQualityRule(r.rule_code) });
  const label = `${open ? "Hide" : "Show"} examples for ${r.rule_code}`;
  return (
    <Fragment>
      <tr className={open ? "row-open" : undefined}>
        <td>
          <button type="button" className={`expander${open ? " open" : ""}`} aria-expanded={open}
            aria-controls={`dq-${r.rule_code}`} aria-label={label} title={label} onClick={toggle}>
            <span aria-hidden="true">▸</span>
          </button>
        </td>
        <td>
          <button type="button" className="linklike" aria-expanded={open} onClick={toggle}>
            <code>{r.rule_code}</code>
          </button>
        </td>
        <td className="wrap">{r.description}</td>
        <td>{r.entity.replace(/_/g, " ")}</td>
        <td>
          {r.severity === "info" ? <span className="badge">for review</span> : (
            <span className={r.action === "rejected" ? "badge crit" : r.action === "corrected" ? "badge accent" : "badge warn"}>
              {r.action}
            </span>
          )}
        </td>
        <td className="num">{fmtInt(r.findings)}</td>
        <td>
          <button type="button" className="button secondary small" disabled={exporting.isPending}
            onClick={() => exporting.mutate()} aria-label={`Download the ${fmtInt(r.findings)} records for ${r.rule_code} as .xlsx`}>
            {exporting.isPending ? "Preparing…" : "Download .xlsx"}
          </button>
          {exporting.isError && <div className="form-error" role="alert">{(exporting.error as Error).message}</div>}
        </td>
      </tr>
      {open && (
        <tr id={`dq-${r.rule_code}`}><td /><td colSpan={6}><Samples rule={r.rule_code} total={r.findings} /></td></tr>
      )}
    </Fragment>
  );
}

const ENTITY_LINKS: Record<string, (id: number) => string> = {
  section: (id) => `/sections/${id}`,
  course: (id) => `/courses/${id}`,
  program: (id) => `/programs/${id}`,
};

function Samples({ rule, total }: { rule: string; total: number }) {
  const samples = useQuery({ queryKey: ["ops", "dq", rule], queryFn: () => api.qualitySamples(rule, 10) });
  if (samples.isPending) return <LoadingBlock label="Loading examples" rows={2} />;
  if (samples.isError) return <ErrorState error={samples.error} />;
  return (
    <div className="samples">
      {samples.data.map((x) => {
        const link = x.entity_id != null ? ENTITY_LINKS[x.entity]?.(x.entity_id) : undefined;
        return (
          <div key={x.dq_issue_id} className="sample">
            <span>{x.entity.replace(/_/g, " ")} {link ? <DrillLink to={link}>#{x.entity_id}</DrillLink> : `#${x.entity_id ?? "–"}`}</span>
            <code className="muted">
              {Object.entries(x.details ?? {}).map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : String(v)}`).join("  ")}
            </code>
          </div>
        );
      })}
      <div className="muted">
        Showing {Math.min(10, total)} of {fmtInt(total)}. <em>Download .xlsx</em> exports all of them, with each
        record as stored now.
      </div>
    </div>
  );
}

const LOAD_STATUS: Record<LoadBatch["status"], string> = { succeeded: "Completed", failed: "Failed", running: "Running" };

function Loads({ rows }: { rows: LoadBatch[] }) {
  const [open, setOpen] = useState<number | null>(null);
  if (rows.length === 0) return <EmptyState>No loads yet.</EmptyState>;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr><th aria-label="Expand" style={{ width: 28 }} /><th className="num">Batch</th><th>Status</th><th>Started</th>
            <th className="num">Duration</th><th className="num">Rows read</th><th className="num">Inserted</th>
            <th className="num">Updated</th><th className="num">Rejected</th><th>Loaded</th><th>File</th></tr>
        </thead>
        <tbody>
          {rows.map((b) => {
            const isOpen = open === b.load_batch_id;
            const label = `${isOpen ? "Hide" : "Show"} details of load ${b.load_batch_id}`;
            return (
              <Fragment key={b.load_batch_id}>
                <tr className={isOpen ? "row-open" : undefined}>
                  <td>
                    <button type="button" className={`expander${isOpen ? " open" : ""}`} aria-expanded={isOpen}
                      aria-controls={`load-${b.load_batch_id}`} aria-label={label} title={label}
                      onClick={() => setOpen(isOpen ? null : b.load_batch_id)}>
                      <span aria-hidden="true">▸</span>
                    </button>
                  </td>
                  <td className="num">{b.load_batch_id}</td>
                  <td>
                    <span className={b.status === "succeeded" ? "badge ok" : b.status === "failed" ? "badge crit" : "badge accent"}
                      title={b.error ?? undefined}>
                      {LOAD_STATUS[b.status]}
                    </span>
                  </td>
                  <td>{when(b.started_at)}</td>
                  <td className="num">{b.duration_s != null ? `${Number(b.duration_s).toFixed(1)} s` : "–"}</td>
                  <td className="num">{fmtInt(b.rows_read)}</td>
                  <td className="num">{fmtInt(b.rows_inserted)}</td>
                  <td className="num">{fmtInt(b.rows_updated)}</td>
                  <td className="num">{b.rows_rejected > 0 ? <strong>{fmtInt(b.rows_rejected)}</strong> : fmtInt(b.rows_rejected)}</td>
                  <td>{b.scope === "workbook" ? "Full workbook" : `Only ${dataTypeLabel(b.scope).toLowerCase()}`}</td>
                  <td title={b.source_file}><code className="muted">{b.file_sha256_prefix}</code></td>
                </tr>
                {isOpen && (
                  <tr id={`load-${b.load_batch_id}`}><td /><td colSpan={10}><LoadDetailPanel batch={b} /></td></tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** One load: counts per table, findings per rule, and every rejected row with why and how it looked in the file. */
function LoadDetailPanel({ batch }: { batch: LoadBatch }) {
  const { isAdmin } = useAuth();
  const detail = useQuery({ queryKey: ["ops", "load", batch.load_batch_id], queryFn: () => api.load(batch.load_batch_id) });
  const rejected = useQuery({
    queryKey: ["ops", "load", batch.load_batch_id, "rejected"],
    queryFn: () => api.loadFindings(batch.load_batch_id, "rejected", 50),
    enabled: batch.rows_rejected > 0 || (detail.data?.rules.some((r) => r.action === "rejected") ?? false),
  });
  const exportRejected = useMutation({ mutationFn: () => api.exportLoad(batch.load_batch_id, "rejected") });
  const exportAll = useMutation({ mutationFn: () => api.exportLoad(batch.load_batch_id) });

  if (detail.isPending) return <LoadingBlock label="Loading the load's details" rows={3} />;
  if (detail.isError) return <ErrorState error={detail.error} />;
  const { tables, rules } = detail.data;
  const rejectedRules = rules.filter((r) => r.action === "rejected");
  const carried = rejectedRules.reduce((n, r) => n + r.carried_over, 0);

  return (
    <div className="load-detail">
      <p className="muted" style={{ marginTop: 0 }}>
        {batch.source_file} · {batch.scope === "workbook" ? "a full workbook (every table)" : `only ${dataTypeLabel(batch.scope).toLowerCase()}`}
        {batch.error ? <> · <span className="form-error">{batch.error}</span></> : null}
      </p>
      {tables.length > 0 && (
        <table className="compact">
          <thead>
            <tr><th>Table</th><th className="num">Read</th><th className="num">Accepted</th><th className="num">Rejected</th>
              <th className="num">Inserted</th><th className="num">Updated</th><th className="num">Unchanged</th></tr>
          </thead>
          <tbody>
            {tables.map((t) => (
              <tr key={t.table}>
                <td>{t.label}</td>
                <td className="num">{t.read == null ? "–" : fmtInt(t.read)}</td>
                <td className="num">{t.accepted == null ? "–" : fmtInt(t.accepted)}</td>
                <td className="num">{t.rejected ? <strong>{fmtInt(t.rejected)}</strong> : fmtInt(t.rejected ?? 0)}</td>
                <td className="num">{t.inserted == null ? "–" : fmtInt(t.inserted)}</td>
                <td className="num">{t.updated == null ? "–" : fmtInt(t.updated)}</td>
                <td className="num">{t.unchanged == null ? "–" : fmtInt(t.unchanged)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <h3 style={{ margin: "14px 0 6px", fontSize: 14 }}>Rejected rows</h3>
      {rejectedRules.length === 0 ? (
        <p className="muted" style={{ margin: 0 }}>No rows were rejected: every row in the file could be stored.</p>
      ) : (
        <>
          <p className="muted" style={{ margin: "0 0 6px" }}>
            {rejectedRules.map((r) => `${r.rule_code} ${fmtInt(r.findings)}`).join(" · ")}
            {carried > 0 && ` (${fmtInt(carried)} carried over from an earlier load of other data, still not stored)`}.
            Each row is shown as it was in the file{isAdmin ? "" : "; student details are masked"}.
          </p>
          {rejected.isPending && <LoadingBlock label="Loading rejected rows" rows={2} />}
          {rejected.isError && <ErrorState error={rejected.error} />}
          {rejected.isSuccess && (
            <div className="samples">
              {rejected.data.map((f) => (
                <div key={f.dq_issue_id} className="sample">
                  <span>
                    {f.file_row != null ? `Row ${f.file_row}` : "Row –"} · {f.entity.replace(/_/g, " ")} #{f.entity_id ?? "–"}
                    {f.from_load_batch != null && <div className="muted">from load {f.from_load_batch}</div>}
                  </span>
                  <span>
                    <strong>{f.rule_code}</strong>: {f.message}
                    <code className="muted" style={{ display: "block" }}>
                      {Object.entries(f.details).map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : String(v)}`).join("  ")}
                    </code>
                    {f.file_values && (
                      <code className="muted" style={{ display: "block" }}>
                        in the file: {Object.entries(f.file_values).map(([k, v]) => `${k}=${v ?? ""}`).join("  ")}
                      </code>
                    )}
                  </span>
                </div>
              ))}
              {rejected.data.length < rejectedRules.reduce((n, r) => n + r.findings, 0) && (
                <div className="muted">Showing the first {rejected.data.length}; the download has all of them.</div>
              )}
            </div>
          )}
        </>
      )}

      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 12 }}>
        {rejectedRules.length > 0 && (
          <button type="button" className="button small" disabled={exportRejected.isPending} onClick={() => exportRejected.mutate()}>
            {exportRejected.isPending ? "Preparing…" : "Download rejected rows (.xlsx)"}
          </button>
        )}
        {rules.length > 0 && (
          <button type="button" className="button secondary small" disabled={exportAll.isPending} onClick={() => exportAll.mutate()}>
            {exportAll.isPending ? "Preparing…" : "Download all findings (.xlsx)"}
          </button>
        )}
      </div>
      {(exportRejected.isError || exportAll.isError) && (
        <div className="form-error" role="alert">{((exportRejected.error ?? exportAll.error) as Error).message}</div>
      )}
    </div>
  );
}
