import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { api } from "../api/client";
import type { CourseTrend, DepartmentCourseTrends } from "../api/types";
import { Change } from "../components/Change";
import { DrillLink, TrailPage } from "../components/Trail";
import { EnrollmentChart, type ChartDatum } from "../components/EnrollmentChart";
import { Sparkline } from "../components/Sparkline";
import { StatTile } from "../components/StatTile";
import { EmptyState, ErrorState, LoadingBlock } from "../components/States";
import { fmtInt, fmtPct } from "../lib/format";
import { comparisonText, currentIndex, seasonalComparisons, twoYearLabel } from "../lib/trends";

type SortKey = "change" | "twoYear" | "demand" | "fill" | "code";

/** One department's trends, course by course. */
export function DepartmentTrendsPage() {
  const id = Number(useParams().id);
  const dept = useQuery({ queryKey: ["trends", "departments", id], queryFn: () => api.departmentCourseTrends(id),
    enabled: Number.isFinite(id) });

  useEffect(() => {
    document.title = `${dept.data?.department_name ?? "Department"} trends · Enrollment Insights`;
  }, [dept.data?.department_name]);

  return (
    <TrailPage here={dept.data?.department_name ?? "Department"} fallback={[{ label: "Trends", to: "/trends" }]}>
      {dept.isPending && <LoadingBlock label="Loading department trends" rows={5} />}
      {dept.isError && <ErrorState error={dept.error} />}
      {dept.isSuccess && <Department d={dept.data} />}
    </TrailPage>
  );
}

function Department({ d }: { d: DepartmentCourseTrends }) {
  const terms = d.terms;
  const idx = currentIndex(terms);
  const now = terms[idx];
  const demand = seasonalComparisons(terms.map((t) => t.demand), terms, idx);
  const offeredNow = d.courses.filter((c) => c.terms[idx].offered).length;
  const data: ChartDatum[] = terms.map((t) => ({
    label: t.term_name, termStatus: t.term_status, primary: t.seats_taken, secondary: t.waitlisted,
    reference: t.capacity, offered: t.sections > 0, fillRate: t.fill_rate,
  }));
  return (
    <>
      <header className="entity-head">
        <h1>{d.department_name}</h1>
        <p className="subtle" style={{ margin: 0 }}>
          {d.college_name} · {d.department_code}. Every course compared with the same season: a year earlier, and
          the average of the two previous years (years a course didn't run are left out of its average).
        </p>
      </header>
      <section className="section tiles" aria-label="Key figures">
        <StatTile label={`Demand · ${now.term_name}`} value={fmtInt(now.demand)}
          sub={`${fmtInt(now.seats_taken)} seated, ${fmtInt(now.waitlisted)} waitlisted`}
          change={demand.lastYear.change} changeLabel={`vs ${demand.lastYear.terms || "last year"}`} />
        <StatTile label={`Demand vs ${twoYearLabel(terms, idx)}`}
          value={demand.twoYear.base == null ? "–" : <Change c={demand.twoYear} label="two earlier years" />}
          sub={demand.twoYear.base == null ? "needs two earlier years of this season"
            : `average ${fmtInt(Math.round(demand.twoYear.base))} (${demand.twoYear.terms})`} />
        <StatTile label="Fill rate" value={fmtPct(now.fill_rate)}
          sub={`${fmtInt(now.capacity)} seats across ${fmtInt(now.sections)} sections`} />
        <StatTile label="Courses offered" value={`${fmtInt(offeredNow)} of ${fmtInt(d.courses.length)}`}
          sub={comparisonText(d.courses.length ? terms.map((_, i) => d.courses.filter((c) => c.terms[i].offered).length) : [],
            terms, idx)} />
      </section>
      <section className="section">
        <EnrollmentChart data={data} title={`${d.department_name} enrollment`}
          description="Seats taken and waitlist per term against the department's scheduled capacity."
          primaryLabel="Seats taken" secondaryLabel="Waitlisted" referenceLabel="Capacity" />
      </section>
      <section className="section card" aria-labelledby="courses-h">
        <Courses courses={d.courses} terms={terms} idx={idx} />
      </section>
    </>
  );
}

function Courses({ courses, terms, idx }: { courses: CourseTrend[]; terms: DepartmentCourseTrends["terms"]; idx: number }) {
  const [sort, setSort] = useState<SortKey>("change");
  const [onlyOffered, setOnlyOffered] = useState(true);
  const now = terms[idx];

  const rows = courses
    .filter((c) => !onlyOffered || c.terms[idx].offered)
    .map((c) => ({
      c, here: c.terms[idx],
      ...seasonalComparisons(c.terms.map((t) => t.demand), c.terms, idx, c.terms.map((t) => t.offered)),
    }));
  rows.sort((a, b) => {
    if (sort === "code") return a.c.code.localeCompare(b.c.code, undefined, { numeric: true });
    if (sort === "demand") return b.here.demand - a.here.demand;
    if (sort === "fill") return (b.here.fill_rate ?? -1) - (a.here.fill_rate ?? -1);
    const key = sort === "twoYear" ? "twoYear" : "lastYear";
    return (b[key].change ?? -Infinity) - (a[key].change ?? -Infinity);
  });

  return (
    <>
      <div className="section-head">
        <h2 id="courses-h">Courses</h2>
        <div style={{ display: "flex", gap: 16, alignItems: "center", flexWrap: "wrap" }}>
          <label className="muted" style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <input type="checkbox" checked={onlyOffered} onChange={(e) => setOnlyOffered(e.target.checked)} />
            Only courses offered in {now.term_name}
          </label>
          <label className="muted" style={{ display: "flex", alignItems: "center", gap: 8 }}>
            Sort by
            <select value={sort} onChange={(e) => setSort(e.target.value as SortKey)}>
              <option value="change">Change vs last year</option>
              <option value="twoYear">Change vs 2-year average</option>
              <option value="demand">Demand now</option>
              <option value="fill">Fill rate</option>
              <option value="code">Course code</option>
            </select>
          </label>
        </div>
      </div>
      {rows.length === 0 ? <EmptyState>No courses {onlyOffered ? `offered in ${now.term_name}` : "in this department"}.</EmptyState> : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Course</th><th>Demand, {terms[0].term_name} – {terms[terms.length - 1].term_name}</th>
                <th className="num">Demand now</th><th className="num">vs last year</th>
                <th className="num" title={twoYearLabel(terms, idx)}>vs 2-year average</th>
                <th className="num">Fill rate</th><th className="num">Sections</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(({ c, here, lastYear, twoYear }) => (
                <tr key={c.course_id}>
                  <td>
                    <DrillLink to={`/courses/${c.course_id}`}>{c.code} {c.course_title}</DrillLink>
                    <div className="muted">
                      {c.course_level}{c.course_status !== "Active" ? ` · ${c.course_status}` : ""}
                      {!here.offered ? ` · not offered in ${now.term_name}` : ""}
                    </div>
                  </td>
                  <td>
                    <Sparkline values={c.terms.map((t) => t.demand)} highlight={idx}
                      label={`${c.code} demand by term: ${c.terms.map((t) => `${t.term_name} ${t.offered ? t.demand : "not offered"}`).join(", ")}`} />
                  </td>
                  <td className="num">{here.offered ? fmtInt(here.demand) : "–"}</td>
                  <td className="num"><Change c={here.offered ? lastYear : { base: null, change: null, terms: "" }} label="last year" /></td>
                  <td className="num"><Change c={here.offered ? twoYear : { base: null, change: null, terms: "" }} label="two earlier years" /></td>
                  <td className="num">{fmtPct(here.fill_rate)}</td>
                  <td className="num">{fmtInt(here.sections)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="muted" style={{ margin: "8px 0 0" }}>
        “–” means there is nothing to compare with: the course didn't run in that term, or not in the earlier years.
      </p>
    </>
  );
}
