import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { OutboxEntry } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { DeliveryBadge } from "./Badges";
import { ErrorState } from "./States";

const ACTIVE = new Set(["pending", "in_flight"]);

/** Publish a forecast run to the SIS and follow its delivery live. */
export function PublishPanel({ runId, termName }: { runId: number; termName: string }) {
  const queryClient = useQueryClient();
  const { isAdmin } = useAuth();
  const key = ["forecast", runId, "publication"];
  const publication = useQuery({
    queryKey: key,
    queryFn: () => api.publication(runId),
    // Poll only while the worker is still working on it.
    refetchInterval: (query) => {
      const data = query.state.data as OutboxEntry | null | undefined;
      return data && ACTIVE.has(data.status) ? 1000 : false;
    },
  });
  const publish = useMutation({
    mutationFn: () => api.publishForecast(runId),
    onSuccess: (entry) => {
      queryClient.setQueryData(key, entry);
      queryClient.invalidateQueries({ queryKey: ["integrations"] });
    },
  });

  const entry = publication.data;
  const canPublish = isAdmin && !entry && !publish.isPending;

  return (
    <section className="section card publish" aria-labelledby="publish-h">
      <div className="section-head">
        <div>
          <h2 id="publish-h">Publish to the SIS</h2>
          <div className="muted">
            Sends this {termName} capacity plan to the student information system, which schedules sections.
          </div>
        </div>
        {canPublish && (
          <button type="button" className="button" onClick={() => publish.mutate()}>Publish to SIS</button>
        )}
      </div>

      {publish.isError && <ErrorState error={publish.error} title="Could not queue the publication" />}
      {entry && <DeliveryStatus entry={entry} />}
      {!entry && !publish.isPending && (
        <p className="muted" style={{ margin: 0 }}>
          Not published yet.{" "}
          {isAdmin
            ? "Delivery runs in the background with automatic retries, so publishing never waits on the SIS."
            : "Only administrators can publish to the SIS."}
        </p>
      )}
    </section>
  );
}

function DeliveryStatus({ entry }: { entry: OutboxEntry }) {
  const retryAt = new Date(entry.next_attempt_at);
  return (
    <div className="delivery">
      <div className="delivery-row">
        <DeliveryBadge status={entry.status} />
        <span>
          Attempt {entry.attempts} of {entry.max_attempts}
          {entry.status === "pending" && entry.attempts > 0 && (
            <span className="muted"> · next try {retryAt.toLocaleTimeString()}</span>
          )}
        </span>
        {entry.external_reference && <span>SIS reference <code>{entry.external_reference}</code></span>}
        <Link to={`/integrations?outbox=${entry.outbox_id}`}>View attempts</Link>
      </div>
      {entry.last_error && entry.status !== "delivered" && (
        <div className="muted">Last error: {entry.last_error}</div>
      )}
    </div>
  );
}
