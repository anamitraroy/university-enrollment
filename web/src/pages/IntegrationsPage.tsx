import { useEffect } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { LoadMore } from "../components/LoadMore";
import { usePagedList } from "../lib/usePagedList";
import { api } from "../api/client";
import type { IntegrationSummary, OutboxEntry } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { DeliveryBadge, ResultBadge } from "../components/Badges";
import { EmptyState, ErrorState, LoadingBlock } from "../components/States";
import { StatTile } from "../components/StatTile";
import { fmtAge, fmtInt, fmtPct } from "../lib/format";
import { describeSyncResult } from "../lib/lmsSync";

const LIVE_MS = 2000;
const time = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : "–");

export function IntegrationsPage() {
  const [params, setParams] = useSearchParams();
  const selected = params.get("outbox") ? Number(params.get("outbox")) : undefined;

  useEffect(() => {
    document.title = "Integrations · Enrollment Insights";
  }, []);

  const select = (id?: number) => {
    const next = new URLSearchParams(params);
    if (id === undefined) next.delete("outbox"); else next.set("outbox", String(id));
    setParams(next, { replace: true });
  };

  return (
    <>
      <header className="entity-head">
        <h1>Integrations</h1>
        <p className="subtle" style={{ margin: 0 }}>
          Two external systems. Forecasts are <strong>published to the SIS</strong> through an outbox: a background
          worker sends them with retries and backoff. Student activity is <strong>pulled from the LMS</strong> by a
          cursor-based sync. Every attempt is logged in the dataset's Integration_Events format.
        </p>
      </header>
      <Summary />
      <LmsSync />
      <Outbox selected={selected} onSelect={select} />
      <Attempts outboxId={selected} onClear={() => select(undefined)} />
    </>
  );
}

function Summary() {
  const summary = useQuery({ queryKey: ["integrations", "summary"], queryFn: api.integrationSummary,
    refetchInterval: LIVE_MS });
  if (summary.isPending) return <LoadingBlock label="Loading summary" />;
  if (summary.isError) return <ErrorState error={summary.error} />;
  const rows: IntegrationSummary[] = summary.data;
  return (
    <section className="section card" aria-labelledby="summary-h">
      <div className="section-head">
        <h2 id="summary-h">Delivery outcomes</h2>
        <span className="muted">Attempts by this app, next to the dataset's integration history</span>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr><th>Source</th><th>System</th><th className="num">Attempts</th><th className="num">Success</th>
              <th className="num">Retrying</th><th className="num">Failure</th><th className="num">Success rate</th>
              <th className="num">Avg attempt #</th></tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.source}-${r.target_system}`}>
                <td>{r.source === "app" ? <span className="badge accent">This app</span> : "Dataset history"}</td>
                <td>{r.target_system}</td>
                <td className="num">{fmtInt(r.total)}</td>
                <td className="num">{fmtInt(r.success)}</td>
                <td className="num">{fmtInt(r.retrying)}</td>
                <td className="num">{fmtInt(r.failure)}</td>
                <td className="num">{fmtPct(r.success_rate)}</td>
                <td className="num">{r.avg_attempt_number?.toFixed(2) ?? "–"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function LmsSync() {
  const queryClient = useQueryClient();
  const { isAdmin } = useAuth();
  const sync = useQuery({ queryKey: ["integrations", "lms"], queryFn: api.lmsSync, refetchInterval: 5000 });
  const run = useMutation({
    mutationFn: api.runLmsSync,
    onSuccess: (data) => {
      queryClient.setQueryData(["integrations", "lms"], data.sync);
      void queryClient.invalidateQueries({ queryKey: ["integrations", "events"] });
      void queryClient.invalidateQueries({ queryKey: ["integrations", "summary"] });
    },
  });

  return (
    <section className="section card" aria-labelledby="lms-h">
      <div className="section-head">
        <h2 id="lms-h">LMS activity sync</h2>
        {isAdmin && (
          <button type="button" className="button small" disabled={run.isPending} onClick={() => run.mutate()}>
            {run.isPending ? "Syncing…" : "Sync now"}
          </button>
        )}
      </div>
      {run.isError && <ErrorState error={run.error} title="Sync failed" />}
      {run.isSuccess && <p className="muted" role="status">{describeSyncResult(run.data.result)}</p>}
      {sync.isPending && <LoadingBlock label="Loading LMS sync status" />}
      {sync.isError && <ErrorState error={sync.error} />}
      {sync.isSuccess && (
        <>
          <div className="tiles" role="group" aria-label="LMS sync health" style={{ marginBottom: 12 }}>
            <StatTile label="Last successful fetch" value={fmtAge(sync.data.last_success_age_s)}
              sub={sync.data.cursor ? <>cursor <code>{sync.data.cursor}</code></> : "not started yet"} />
            <StatTile label="Events stored (24 h)" value={fmtInt(sync.data.received_24h)}
              sub={`${fmtInt(sync.data.stored_total)} in total`} />
            <StatTile label="Rejected (24 h)" value={fmtInt(sync.data.rejected_24h)}
              sub={`${fmtInt(sync.data.events_rejected)} in total`} />
            <StatTile label="Failures in a row" value={fmtInt(sync.data.consecutive_failures)}
              sub={sync.data.last_error ?? "last fetch succeeded"} />
          </div>
          {sync.data.recent_rejects.length > 0 && <LmsRejects />}
        </>
      )}
    </section>
  );
}

function LmsRejects() {
  const list = usePagedList(["integrations", "lms", "rejects"], (limit, offset) => api.lmsRejects(limit, offset),
    { refetchInterval: 15_000 });
  if (list.query.isError) return <ErrorState error={list.query.error} />;
  return (
    <div className="table-wrap">
      <table>
        <caption className="muted" style={{ textAlign: "left" }}>Latest rejected events</caption>
        <thead><tr><th>Received</th><th>LMS event</th><th>Reason</th></tr></thead>
        <tbody>
          {list.rows.map((r) => (
            <tr key={r.reject_id}>
              <td>{time(r.received_at)}</td>
              <td><code className="muted">{r.external_id}</code></td>
              <td className="wrap">{r.reason}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <LoadMore shown={list.rows.length} hasMore={list.hasMore} expanded={list.expanded} noun="rejected events"
        loading={list.query.isFetching && list.query.isPlaceholderData} onMore={list.loadMore} onAll={list.loadAll}
        onFewer={list.reset} />
    </div>
  );
}

function Outbox({ selected, onSelect }: { selected?: number; onSelect: (id?: number) => void }) {
  const queryClient = useQueryClient();
  const { isAdmin } = useAuth();
  const list = usePagedList(["integrations", "outbox"], (limit, offset) => api.outbox(limit, offset),
    { refetchInterval: LIVE_MS });
  const outbox = list.query;
  const retry = useMutation({
    mutationFn: (id: number) => api.retryOutbox(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["integrations"] }),
  });

  return (
    <section className="section card" aria-labelledby="outbox-h">
      <div className="section-head">
        <h2 id="outbox-h">Deliveries</h2>
        <span className="muted">Updates live</span>
      </div>
      {retry.isError && <ErrorState error={retry.error} title="Retry failed" />}
      {outbox.isPending && <LoadingBlock label="Loading deliveries" />}
      {outbox.isError && <ErrorState error={outbox.error} />}
      {outbox.isSuccess && list.rows.length === 0 && (
        <EmptyState>Nothing published yet. Publish a forecast from the <Link to="/forecast">Forecast</Link> page.</EmptyState>
      )}
      {outbox.isSuccess && list.rows.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>#</th><th>What</th><th>Status</th><th className="num">Attempts</th><th>SIS reference</th>
                <th>Last error</th><th>Updated</th><th /></tr>
            </thead>
            <tbody>
              {list.rows.map((o: OutboxEntry) => (
                <tr key={o.outbox_id} className={o.outbox_id === selected ? "selected" : undefined}>
                  <td>{o.outbox_id}</td>
                  <td>
                    {o.aggregate_type === "forecast_run" ? `Forecast run ${o.aggregate_id}` : o.aggregate_type}
                    <div className="muted"><code>{o.idempotency_key}</code></div>
                  </td>
                  <td><DeliveryBadge status={o.status} /></td>
                  <td className="num">{o.attempts} / {o.max_attempts}</td>
                  <td>{o.external_reference ? <code>{o.external_reference}</code> : "–"}</td>
                  <td className="wrap muted">{o.status === "delivered" ? "–" : o.last_error ?? "–"}</td>
                  <td>{time(o.updated_at)}</td>
                  <td style={{ display: "flex", gap: 8 }}>
                    <button type="button" className="button secondary small" onClick={() => onSelect(o.outbox_id)}>
                      Attempts
                    </button>
                    {o.status === "failed" && isAdmin && (
                      <button type="button" className="button small" disabled={retry.isPending}
                        onClick={() => retry.mutate(o.outbox_id)}>Retry</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <LoadMore shown={list.rows.length} hasMore={list.hasMore} expanded={list.expanded} noun="deliveries"
            loading={list.query.isFetching && list.query.isPlaceholderData} onMore={list.loadMore}
            onAll={list.loadAll} onFewer={list.reset} />
        </div>
      )}
    </section>
  );
}

function Attempts({ outboxId, onClear }: { outboxId?: number; onClear: () => void }) {
  const list = usePagedList(["integrations", "events", outboxId ?? "all"],
    (limit, offset) => api.integrationEvents("app", outboxId, limit, offset), { refetchInterval: LIVE_MS });
  const events = list.query;
  return (
    <section className="section card" aria-labelledby="attempts-h">
      <div className="section-head">
        <h2 id="attempts-h">Attempt log{outboxId ? ` · delivery #${outboxId}` : ""}</h2>
        {outboxId && <button type="button" className="button secondary small" onClick={onClear}>Show all</button>}
      </div>
      {events.isPending && <LoadingBlock label="Loading attempts" />}
      {events.isError && <ErrorState error={events.error} />}
      {events.isSuccess && list.rows.length === 0 && <EmptyState>No attempts yet.</EmptyState>}
      {events.isSuccess && list.rows.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>Requested</th><th>System</th><th className="num">Delivery</th><th className="num">Attempt</th>
                <th>Result</th>
                <th className="num">HTTP</th><th>Error</th><th>Request ID</th></tr>
            </thead>
            <tbody>
              {list.rows.map((e) => (
                <tr key={e.integration_event_id}>
                  <td>{time(e.requested_at)}</td>
                  <td>{e.target_system}<div className="muted">{e.event_type}</div></td>
                  <td className="num">{e.outbox_id ?? "–"}</td>
                  <td className="num">{e.attempt_number}</td>
                  <td><ResultBadge result={e.result} /></td>
                  <td className="num">{e.http_status ?? "–"}</td>
                  <td className="wrap muted">{e.error_message ?? "–"}</td>
                  <td><code className="muted">{e.request_id ?? "–"}</code></td>
                </tr>
              ))}
            </tbody>
          </table>
          <LoadMore shown={list.rows.length} hasMore={list.hasMore} expanded={list.expanded} noun="attempts"
            loading={list.query.isFetching && list.query.isPlaceholderData} onMore={list.loadMore}
            onAll={list.loadAll} onFewer={list.reset} />
        </div>
      )}
    </section>
  );
}
