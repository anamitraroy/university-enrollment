import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { DepartmentTrend, TermTrend } from "../api/types";
import { Change } from "../components/Change";
import { DrillLink, TrailPage } from "../components/Trail";
import { EnrollmentChart, type ChartDatum } from "../components/EnrollmentChart";
import { Sparkline } from "../components/Sparkline";
import { StatTile } from "../components/StatTile";
import { ErrorState, LoadingBlock } from "../components/States";
import { fmtChange, fmtInt, fmtPct } from "../lib/format";
import { comparisonText, currentIndex, seasonalComparisons, twoYearLabel } from "../lib/trends";

type SortKey = "change" | "twoYear" | "name" | "fill";

export function TrendsPage() {
  const terms = useQuery({ queryKey: ["trends", "terms"], queryFn: api.termTrends });
  const depts = useQuery({ queryKey: ["trends", "departments"], queryFn: api.departmentTrends });

  useEffect(() => {
    document.title = "Trends · Enrollment Insights";
  }, []);

  return (
    <TrailPage here="Trends" showCrumbs={false}>
      <header className="entity-head">
        <h1>Enrollment trends</h1>
        <p className="subtle" style={{ margin: 0 }}>
          Each term is compared with the same season, because Spring terms run busier than Fall: with the same term a
          year earlier, and with that term's average over the two previous years, which evens out one unusual year.
        </p>
      </header>
      {terms.isPending && <LoadingBlock label="Loading trends" rows={4} />}
      {terms.isError && <ErrorState error={terms.error} />}
      {terms.isSuccess && <Institution terms={terms.data} />}

      <section className="section card">
        <div className="section-head"><h2>Departments</h2></div>
        {depts.isPending && <LoadingBlock label="Loading departments" />}
        {depts.isError && <ErrorState error={depts.error} />}
        {depts.isSuccess && terms.isSuccess && <Departments depts={depts.data} terms={terms.data} />}
      </section>
    </TrailPage>
  );
}

function Institution({ terms }: { terms: TermTrend[] }) {
  const idx = currentIndex(terms);
  const current = terms[idx];
  const demand = seasonalComparisons(terms.map((t) => t.demand), terms, idx);
  const data: ChartDatum[] = terms.map((t) => ({
    label: t.term_name, termStatus: t.term_status, primary: t.seats_taken, secondary: t.waitlisted,
    reference: t.capacity, offered: t.sections > 0, fillRate: t.fill_rate,
  }));
  return (
    <>
      <section className="section tiles" aria-label="Key figures">
        <StatTile label={`Demand · ${current.term_name}`} value={fmtInt(current.demand)}
          sub={`${fmtInt(current.seats_taken)} seated, ${fmtInt(current.waitlisted)} waitlisted`}
          change={demand.lastYear.change} changeLabel={`vs ${demand.lastYear.terms || "last year"}`} />
        <StatTile label={`Demand vs ${twoYearLabel(terms, idx)}`}
          value={demand.twoYear.base == null ? "–" : fmtChange(demand.twoYear.change)}
          sub={demand.twoYear.base == null ? "needs two earlier years of this season"
            : `average ${fmtInt(Math.round(demand.twoYear.base))} (${demand.twoYear.terms})`} />
        <StatTile label="Fill rate" value={fmtPct(current.fill_rate)}
          sub={`${fmtInt(current.capacity)} seats across ${fmtInt(current.sections)} sections`} />
        <StatTile label="Drop rate" value={fmtPct(current.drop_rate)} sub={`${fmtInt(current.dropped)} drops`} />
        <StatTile label="Courses offered" value={fmtInt(current.courses_offered)}
          sub={comparisonText(terms.map((t) => t.courses_offered), terms, idx)} />
      </section>
      <section className="section">
        <EnrollmentChart data={data} title="Institution-wide enrollment"
          description="Seats taken and waitlist per term against total scheduled capacity."
          primaryLabel="Seats taken" secondaryLabel="Waitlisted" referenceLabel="Capacity" />
      </section>
    </>
  );
}

function Departments({ depts, terms }: { depts: DepartmentTrend[]; terms: TermTrend[] }) {
  const [sort, setSort] = useState<SortKey>("change");
  const idx = currentIndex(terms);
  const current = terms[idx];

  const rows = depts.map((d) => {
    const cmp = seasonalComparisons(d.terms.map((t) => t.demand), d.terms, idx);
    return { d, now: d.terms[idx], ...cmp };
  });
  rows.sort((a, b) => {
    if (sort === "name") return a.d.department_name.localeCompare(b.d.department_name);
    if (sort === "fill") return (b.now.fill_rate ?? -1) - (a.now.fill_rate ?? -1);
    const key = sort === "twoYear" ? "twoYear" : "lastYear";
    return (b[key].change ?? -Infinity) - (a[key].change ?? -Infinity);
  });

  return (
    <>
      <div className="section-head" style={{ marginTop: -4 }}>
        <span className="muted">{current.term_name} demand. Select a department for its courses.</span>
        <label className="muted" style={{ display: "flex", alignItems: "center", gap: 8 }}>
          Sort by
          <select value={sort} onChange={(e) => setSort(e.target.value as SortKey)}>
            <option value="change">Change vs last year</option>
            <option value="twoYear">Change vs 2-year average</option>
            <option value="fill">Fill rate</option>
            <option value="name">Name</option>
          </select>
        </label>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Department</th><th>Demand, {terms[0].term_name} – {terms[terms.length - 1].term_name}</th>
              <th className="num">Demand now</th><th className="num">vs last year</th>
              <th className="num" title={twoYearLabel(terms, idx)}>vs 2-year average</th>
              <th className="num">Fill rate</th><th className="num">Sections</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ d, now, lastYear, twoYear }) => (
              <tr key={d.department_id}>
                <td>
                  <DrillLink to={`/trends/departments/${d.department_id}`}>{d.department_name}</DrillLink>
                  <div className="muted">{d.college_name}</div>
                </td>
                <td>
                  <Sparkline values={d.terms.map((t) => t.demand)} highlight={idx}
                    label={`${d.department_name} demand by term: ${d.terms.map((t) => `${t.term_name} ${t.demand}`).join(", ")}`} />
                </td>
                <td className="num">{fmtInt(now.demand)}</td>
                <td className="num"><Change c={lastYear} label="last year" /></td>
                <td className="num"><Change c={twoYear} label="two earlier years" /></td>
                <td className="num">{fmtPct(now.fill_rate)}</td>
                <td className="num">{fmtInt(now.sections)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
