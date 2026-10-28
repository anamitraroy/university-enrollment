import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { DepartmentTrend, TermTrend } from "../api/types";
import { EnrollmentChart, type ChartDatum } from "../components/EnrollmentChart";
import { Sparkline } from "../components/Sparkline";
import { StatTile } from "../components/StatTile";
import { ErrorState, LoadingBlock } from "../components/States";
import { fmtChange, fmtInt, fmtPct, relativeChange } from "../lib/format";

type SortKey = "change" | "name" | "fill";

export function TrendsPage() {
  const terms = useQuery({ queryKey: ["trends", "terms"], queryFn: api.termTrends });
  const depts = useQuery({ queryKey: ["trends", "departments"], queryFn: api.departmentTrends });

  useEffect(() => {
    document.title = "Trends · Enrollment Insights";
  }, []);

  return (
    <>
      <header className="entity-head">
        <h1>Enrollment trends</h1>
        <p className="subtle" style={{ margin: 0 }}>
          Every comparison is against the same season a year earlier: Spring terms run busier than Fall.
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
    </>
  );
}

function currentTerm(terms: TermTrend[]): TermTrend {
  return terms.find((t) => t.term_status === "Active") ?? terms[terms.length - 1];
}

function Institution({ terms }: { terms: TermTrend[] }) {
  const current = currentTerm(terms);
  const lastYear = terms.find((t) => t.term_seq === current.term_seq - 2);
  const data: ChartDatum[] = terms.map((t) => ({
    label: t.term_name, termStatus: t.term_status, primary: t.seats_taken, secondary: t.waitlisted,
    reference: t.capacity, offered: t.sections > 0, fillRate: t.fill_rate,
  }));
  return (
    <>
      <section className="section tiles" aria-label="Key figures">
        <StatTile label={`Demand · ${current.term_name}`} value={fmtInt(current.demand)}
          sub={`${fmtInt(current.seats_taken)} seated, ${fmtInt(current.waitlisted)} waitlisted`}
          change={relativeChange(current.demand, lastYear?.demand)} changeLabel={`vs ${lastYear?.term_name ?? "last year"}`} />
        <StatTile label="Fill rate" value={fmtPct(current.fill_rate)}
          sub={`${fmtInt(current.capacity)} seats across ${fmtInt(current.sections)} sections`} />
        <StatTile label="Drop rate" value={fmtPct(current.drop_rate)} sub={`${fmtInt(current.dropped)} drops`} />
        <StatTile label="Courses offered" value={fmtInt(current.courses_offered)}
          change={relativeChange(current.courses_offered, lastYear?.courses_offered)}
          changeLabel={`vs ${lastYear?.term_name ?? "last year"}`} />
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
  const current = currentTerm(terms);
  const idx = terms.findIndex((t) => t.term_id === current.term_id);

  const rows = depts.map((d) => {
    const now = d.terms[idx];
    const prior = d.terms[idx - 2];
    return { d, now, change: relativeChange(now.demand, prior?.demand), priorName: prior?.term_name };
  });
  rows.sort((a, b) => {
    if (sort === "name") return a.d.department_name.localeCompare(b.d.department_name);
    if (sort === "fill") return (b.now.fill_rate ?? -1) - (a.now.fill_rate ?? -1);
    return (b.change ?? -Infinity) - (a.change ?? -Infinity);
  });

  return (
    <>
      <div className="section-head" style={{ marginTop: -4 }}>
        <span className="muted">{current.term_name} compared with the same term last year</span>
        <label className="muted" style={{ display: "flex", alignItems: "center", gap: 8 }}>
          Sort by
          <select value={sort} onChange={(e) => setSort(e.target.value as SortKey)}>
            <option value="change">Change vs last year</option>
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
              <th className="num">Fill rate</th><th className="num">Sections</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ d, now, change, priorName }) => (
              <tr key={d.department_id}>
                <td>{d.department_name}<div className="muted">{d.college_name}</div></td>
                <td>
                  <Sparkline values={d.terms.map((t) => t.demand)} highlight={idx}
                    label={`${d.department_name} demand by term: ${d.terms.map((t) => `${t.term_name} ${t.demand}`).join(", ")}`} />
                </td>
                <td className="num">{fmtInt(now.demand)}</td>
                <td className="num">
                  <span className={change == null ? undefined : change > 0.005 ? "delta-up" : change < -0.005 ? "delta-down" : undefined}
                    title={priorName ? `vs ${priorName}` : undefined}>
                    {fmtChange(change)}
                  </span>
                </td>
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
