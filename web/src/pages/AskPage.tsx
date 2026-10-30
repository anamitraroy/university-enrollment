import { useEffect, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { DrillLink, TrailPage } from "../components/Trail";
import { api } from "../api/client";
import type { AskResponse } from "../api/types";
import { ErrorState, LoadingBlock } from "../components/States";
import { EXAMPLE_QUESTIONS, describeToolCall } from "../lib/assistant";
import { useFeatures } from "../lib/useFeatures";

export function AskPage() {
  const features = useFeatures();
  useEffect(() => {
    document.title = "Ask · Enrollment Insights";
  }, []);

  return (
    <TrailPage here="Ask" showCrumbs={false}>
      <header className="entity-head">
        <h1>Ask a question</h1>
        <p className="subtle" style={{ margin: 0 }}>
          Ask about courses, programs, enrollment, trends, the forecast or data quality in plain English. An LLM
          (large language model){features.data?.assistant_provider === "ollama" ? " running on this server with Ollama" : ""}
          {" "}answers from the enrollment database behind these pages: the latest loaded data (the workbook and
          any uploads since) and the latest forecast run. It can only read, through the same queries these pages
          use; it never sees individual students' names, emails or records, and it doesn't use the internet or
          general knowledge for figures.
        </p>
        <details className="subtle" style={{ marginTop: 8 }}>
          <summary style={{ cursor: "pointer" }}>What it can look up</summary>
          <ul style={{ margin: "6px 0 0", paddingLeft: 20 }}>
            <li>Search courses and programs by code or name (typos are fine)</li>
            <li>A course: its enrollment in every term and its line in the latest forecast; its sections, optionally in one term</li>
            <li>A section: seats, waitlist, fill and drop rates, grades, which programs its students come from, activity counts</li>
            <li>A program: students by status, and the enrollments its students took per term</li>
            <li>Enrollment per term, institution-wide or per department (sections, capacity, seats, waitlist, demand)</li>
            <li>The latest forecast: next-term demand with its range, capacity flags, recommended sections, model accuracy</li>
            <li>Data-quality findings of the latest load, rule by rule</li>
          </ul>
          <p style={{ margin: "6px 0 0" }}>
            Each answer lists what it looked up, linked to the page that shows the same figures.
          </p>
        </details>
      </header>
      {features.isPending && <LoadingBlock label="Checking the assistant" rows={1} />}
      {features.isSuccess && !features.data.assistant && (
        <section className="section card">
          <p style={{ margin: 0 }}>
            {features.data.assistant_status
              ? <>The LLM isn't available right now: {features.data.assistant_status}. </>
              : <>No LLM is configured on this deployment (<code>LLM_PROVIDER</code> is empty). </>}
            {features.data.assistant_provider === "ollama" || !features.data.assistant_provider
              ? <>An administrator starts the local LLM with <code>make ai</code> (it downloads the model the first
                time).</>
              : <>An administrator can check the <code>LLM_*</code> settings in <code>.env</code>.</>}
          </p>
        </section>
      )}
      {features.isSuccess && features.data.assistant && <Assistant />}
    </TrailPage>
  );
}

function Assistant() {
  const queryClient = useQueryClient();
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<AskResponse | null>(null);
  const history = useQuery({ queryKey: ["assistant", "history"], queryFn: () => api.askHistory(10) });
  const ask = useMutation({
    mutationFn: (q: string) => api.ask(q),
    onSuccess: (res) => {
      setAnswer(res);
      void queryClient.invalidateQueries({ queryKey: ["assistant", "history"] });
    },
  });
  const submit = (e?: FormEvent, q = question) => {
    e?.preventDefault();
    if (q.trim().length < 3) return;
    setQuestion(q);
    setAnswer(null);
    ask.mutate(q.trim());
  };

  return (
    <>
      <section className="section card" aria-labelledby="ask-h">
        <h2 id="ask-h" className="visually-hidden">Your question</h2>
        <form onSubmit={submit} style={{ display: "grid", gap: 10 }}>
          <label className="field">
            <span>Question</span>
            <textarea value={question} onChange={(e) => setQuestion(e.target.value)} rows={3} maxLength={1000}
              placeholder="e.g. Which courses are likely to be over capacity next term?"
              onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) submit(); }}
              style={{ font: "inherit", padding: 10, resize: "vertical" }} />
          </label>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <button type="submit" className="button" disabled={ask.isPending || question.trim().length < 3}>
              {ask.isPending ? "Thinking…" : "Ask"}
            </button>
            <span className="muted">Try:</span>
            {EXAMPLE_QUESTIONS.map((q) => (
              <button key={q} type="button" className="button secondary small" disabled={ask.isPending}
                onClick={() => submit(undefined, q)}>{q}</button>
            ))}
          </div>
        </form>
      </section>

      {ask.isPending && (
        <>
          <p className="muted" role="status" style={{ margin: "0 0 8px" }}>
            Looking up the figures and writing the answer. A local LLM on a CPU can take a minute or two, longer for
            the first question after it starts.
          </p>
          <LoadingBlock label="Looking up the figures" rows={3} />
        </>
      )}
      {ask.isError && <ErrorState error={ask.error} title="No answer" />}
      {answer && (
        <section className="section card" aria-labelledby="answer-h" aria-live="polite">
          <h2 id="answer-h">Answer</h2>
          <p style={{ whiteSpace: "pre-wrap", lineHeight: 1.6, marginTop: 0 }}>{answer.answer}</p>
          {answer.tools.length > 0 && (
            <>
              <h3 style={{ fontSize: 14, marginBottom: 6 }}>Data used</h3>
              <ul style={{ margin: 0, paddingLeft: 18 }}>
                {answer.tools.map((t, i) => {
                  const { label, href } = describeToolCall(t);
                  return (
                    <li key={i} className={t.ok ? undefined : "muted"}>
                      {href ? <DrillLink to={href}>{label}</DrillLink> : label}: {t.summary}
                    </li>
                  );
                })}
              </ul>
            </>
          )}
          <p className="muted" style={{ fontSize: 12, marginBottom: 0 }}>
            Answered by the LLM {answer.model} · {(answer.latency_ms / 1000).toFixed(1)} s
            {answer.prompt_tokens != null ? ` · ${answer.prompt_tokens + (answer.completion_tokens ?? 0)} tokens` : ""}.
            Generated text: check important figures on the linked pages.
          </p>
        </section>
      )}

      {history.isSuccess && history.data.length > 0 && (
        <section className="section card" aria-labelledby="history-h">
          <h2 id="history-h">Your recent questions</h2>
          <ul style={{ margin: 0, paddingLeft: 18, display: "grid", gap: 8 }}>
            {history.data.map((h) => (
              <li key={h.interaction_id}>
                <button type="button" className="linklike" onClick={() => submit(undefined, h.question ?? "")}>
                  {h.question}
                </button>
                <div className="muted" style={{ fontSize: 13 }}>
                  {h.status === "answered" ? h.answer?.slice(0, 200) : (
                    <span title={h.error ?? undefined}>No answer: the LLM couldn't answer this time.</span>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}
