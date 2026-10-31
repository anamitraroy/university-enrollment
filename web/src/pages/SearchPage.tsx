import { useEffect } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { SearchType } from "../api/types";
import { EmptyState, ErrorState, LoadingBlock } from "../components/States";
import { DrillLink, TrailPage } from "../components/Trail";
import { catalogLine, searchSummary, totalFor } from "../lib/searchSummary";
import { useDebouncedValue } from "../lib/useDebouncedValue";

const TYPES: { value: SearchType; label: string }[] = [
  { value: "all", label: "All" },
  { value: "course", label: "Courses" },
  { value: "program", label: "Programs" },
];

export function SearchPage() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const type = (TYPES.find((t) => t.value === params.get("type"))?.value ?? "all") as SearchType;
  const debouncedQ = useDebouncedValue(q.trim(), 250);

  useEffect(() => {
    document.title = "Search · Enrollment Insights";
  }, []);

  const search = useQuery({
    queryKey: ["search", debouncedQ, type],
    queryFn: () => api.search(debouncedQ, type, 30),
    placeholderData: keepPreviousData,
  });

  const update = (next: { q?: string; type?: SearchType }) => {
    const merged = new URLSearchParams(params);
    if (next.q !== undefined) (next.q ? merged.set("q", next.q) : merged.delete("q"));
    if (next.type !== undefined) (next.type === "all" ? merged.delete("type") : merged.set("type", next.type));
    setParams(merged, { replace: true });
  };

  const results = search.data?.results ?? [];
  const totals = search.data?.totals;       // undefined only from an older API: the page then shows no counts
  const catalog = search.data?.catalog;

  return (
    <TrailPage here="Search" showCrumbs={false}>
      <section className="search-hero">
        <h1>Find a course or program</h1>
        <p className="subtle" style={{ margin: 0 }}>
          See current and past enrollment, drill into sections, and spot trends. Typos are fine.
        </p>
        {catalog && <p className="catalog-count" style={{ margin: 0 }}>{catalogLine(catalog)}</p>}
        <div className="search-box" role="search">
          <label htmlFor="q" className="visually-hidden">Search courses and programs</label>
          <input
            id="q"
            className="search-input"
            type="search"
            placeholder="e.g. CS 110, data science, nursing"
            autoComplete="off"
            autoFocus
            value={q}
            onChange={(e) => update({ q: e.target.value })}
          />
          <div className="segmented" role="group" aria-label="Result type">
            {TYPES.map((t) => (
              <button key={t.value} type="button" aria-pressed={type === t.value} onClick={() => update({ type: t.value })}>
                {t.label}
                {totals && <>{" "}<span className="count-pill">{totalFor(totals, t.value).toLocaleString("en-US")}</span></>}
              </button>
            ))}
          </div>
        </div>
      </section>

      <section className="section" aria-live="polite" aria-busy={search.isFetching}>
        <div className="muted">
          {search.isSuccess && (totals ? searchSummary(debouncedQ, type, totals, results.length)
            : `${results.length} result${results.length === 1 ? "" : "s"}`)}
        </div>

        {search.isPending && <LoadingBlock label="Searching" rows={5} />}
        {search.isError && <ErrorState error={search.error} title="Search failed" />}
        {search.isSuccess && results.length === 0 && (
          <EmptyState>
            No courses or programs match “{debouncedQ}”. Try fewer words, or a course code like <strong>CS 110</strong>.
          </EmptyState>
        )}

        {results.length > 0 && (
          <ul className="results" style={{ opacity: search.isPlaceholderData ? 0.6 : 1 }}>
            {results.map((r) => (
              <li className="result" key={`${r.type}-${r.id}`}>
                <DrillLink className="card-link" to={`/${r.type === "course" ? "courses" : "programs"}/${r.id}`}>
                  <span className="code">{r.code}</span>
                  <span className="name">{r.name}</span>
                  <span className="meta">
                    {r.context} · {r.detail}
                  </span>
                  <span className="kind">
                    {r.status !== "Active" && <span className="badge warn">{r.status}</span>}
                    <span className="badge">{r.type === "course" ? "Course" : "Program"}</span>
                  </span>
                </DrillLink>
              </li>
            ))}
          </ul>
        )}
      </section>
    </TrailPage>
  );
}
