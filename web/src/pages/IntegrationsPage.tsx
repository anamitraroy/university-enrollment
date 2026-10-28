import { useEffect } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { IntegrationSummary, OutboxEntry } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { DeliveryBadge, ResultBadge } from "../components/Badges";
import { EmptyState, ErrorState, LoadingBlock } from "../components/States";
import { fmtInt, fmtPct } from "../lib/format";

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
          Forecasts published to the student information system (SIS). Deliveries go through an outbox: a background
          worker sends them with retries and backoff, and every attempt is logged in the dataset's
          Integration_Events format.
        </p>
      </header>
      <Summary />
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

function Outbox({ selected, onSelect }: { selected?: number; onSelect: (id?: number) => void }) {
  const queryClient = useQueryClient();
  const { isAdmin } = useAuth();
  const outbox = useQuery({ queryKey: ["integrations", "outbox"], queryFn: api.outbox, refetchInterval: LIVE_MS });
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
      {outbox.isSuccess && outbox.data.length === 0 && (
        <EmptyState>Nothing published yet. Publish a forecast from the <Link to="/forecast">Forecast</Link> page.</EmptyState>
      )}
      {outbox.isSuccess && outbox.data.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>#</th><th>What</th><th>Status</th><th className="num">Attempts</th><th>SIS reference</th>
                <th>Last error</th><th>Updated</th><th /></tr>
            </thead>
            <tbody>
              {outbox.data.map((o: OutboxEntry) => (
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
        </div>
      )}
    </section>
  );
}

function Attempts({ outboxId, onClear }: { outboxId?: number; onClear: () => void }) {
  const events = useQuery({
    queryKey: ["integrations", "events", outboxId ?? "all"],
    queryFn: () => api.integrationEvents("app", outboxId, 100),
    refetchInterval: LIVE_MS,
  });
  return (
    <section className="section card" aria-labelledby="attempts-h">
      <div className="section-head">
        <h2 id="attempts-h">Attempt log{outboxId ? ` · delivery #${outboxId}` : ""}</h2>
        {outboxId && <button type="button" className="button secondary small" onClick={onClear}>Show all</button>}
      </div>
      {events.isPending && <LoadingBlock label="Loading attempts" />}
      {events.isError && <ErrorState error={events.error} />}
      {events.isSuccess && events.data.length === 0 && <EmptyState>No delivery attempts yet.</EmptyState>}
      {events.isSuccess && events.data.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>Requested</th><th className="num">Delivery</th><th className="num">Attempt</th><th>Result</th>
                <th className="num">HTTP</th><th>Error</th><th>Request ID</th></tr>
            </thead>
            <tbody>
              {events.data.map((e) => (
                <tr key={e.integration_event_id}>
                  <td>{time(e.requested_at)}</td>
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
        </div>
      )}
    </section>
  );
}
