import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import { useFeatures } from "../lib/useFeatures";
import { ErrorState } from "./States";

interface Props {
  target: "forecast" | "load";
  id: number;
  title: string;
}

/** A stored plain-English summary (forecast run or data load), with Generate / Regenerate. */
export function GeneratedSummary({ target, id, title }: Props) {
  const queryClient = useQueryClient();
  const features = useFeatures();
  const key = ["summary", target, id];
  const summary = useQuery({
    queryKey: key,
    queryFn: () => (target === "forecast" ? api.forecastSummary(id) : api.loadSummary(id)),
  });
  const generate = useMutation({
    mutationFn: () => (target === "forecast" ? api.generateForecastSummary(id) : api.generateLoadSummary(id)),
    onSuccess: (data) => queryClient.setQueryData(key, data),
  });
  const enabled = features.data?.assistant ?? false;
  const text = summary.data?.summary;

  return (
    <section className="section card" aria-labelledby={`summary-${target}-h`}>
      <div className="section-head">
        <h2 id={`summary-${target}-h`}>{title}</h2>
        {enabled && (
          <button type="button" className="button secondary small" disabled={generate.isPending}
            onClick={() => generate.mutate()}>
            {generate.isPending ? "Writing… (up to a minute or two)" : text ? "Regenerate" : "Generate summary"}
          </button>
        )}
      </div>
      {generate.isError && <ErrorState error={generate.error} title="Could not write the summary" />}
      {text ? (
        <>
          <p style={{ margin: "0 0 6px", lineHeight: 1.55 }}>{text}</p>
          <p className="muted" style={{ margin: 0, fontSize: 12 }}>
            Written by the LLM{features.data?.assistant_model ? ` ${features.data.assistant_model}` : ""} from the figures on this page
            {summary.data?.summary_at ? ` · ${new Date(summary.data.summary_at).toLocaleString()}` : ""}. Check the
            figures before sharing.
          </p>
        </>
      ) : (
        <p className="muted" style={{ margin: 0 }}>
          {enabled
            ? "No summary yet. Generate one to get a plain-English briefing of the figures below."
            : features.data?.assistant_status
              ? `Plain-English summaries aren't available right now (LLM: ${features.data.assistant_status}).`
              : "Plain-English summaries are off: no LLM is configured. An administrator can start the local LLM with `make ai`."}
        </p>
      )}
    </section>
  );
}
