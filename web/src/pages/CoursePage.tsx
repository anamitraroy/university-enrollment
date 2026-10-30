import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { api } from "../api/client";
import type { TermEnrollment } from "../api/types";
import { DrillLink, TrailPage } from "../components/Trail";
import { RiskBadge } from "../components/Badges";
import { EnrollmentChart, type ChartDatum } from "../components/EnrollmentChart";
import { StatTile } from "../components/StatTile";
import { ErrorState, LoadingBlock } from "../components/States";
import { fmtInt, fmtPct, relativeChange, termStatusLabel } from "../lib/format";
import { NotFoundPage } from "./NotFoundPage";

const SEARCH = [{ label: "Search", to: "/" }];

export function CoursePage() {
  const id = Number(useParams().id);
  const valid = Number.isInteger(id) && id > 0;

  const course = useQuery({ queryKey: ["course", id], queryFn: () => api.course(id), enabled: valid });
  const history = useQuery({
    queryKey: ["course", id, "enrollment"],
    queryFn: () => api.courseEnrollment(id),
    enabled: valid,
  });

  useEffect(() => {
    if (course.data) document.title = `${course.data.code} ${course.data.course_title} · Enrollment Insights`;
  }, [course.data]);

  if (!valid) return <NotFoundPage />;
  if (course.isError) return <TrailPage here="Course" fallback={SEARCH}><ErrorState error={course.error} /></TrailPage>;
  if (course.isPending) return <TrailPage here="Course" fallback={SEARCH}><LoadingBlock label="Loading course" rows={4} /></TrailPage>;

  const c = course.data;
  return (
    <TrailPage here={`${c.code} ${c.course_title}`} fallback={SEARCH}>
      <header className="entity-head">
        <div className="entity-code">{c.code}</div>
        <h1>{c.course_title}</h1>
        <div className="chips">
          <DrillLink className="badge badge-link" to={`/trends/departments/${c.department.department_id}`}
            title={`${c.department.department_name}: trends of every course in the department`}>
            {c.department.department_name}
          </DrillLink>
          <span className="badge">{c.course_level}</span>
          <span className="badge">{c.course_type}</span>
          <span className="badge">{c.credits} credits</span>
          {c.status !== "Active" && <span className="badge warn">{c.status} in catalog</span>}
        </div>
      </header>

      {history.isError && <ErrorState error={history.error} title="Enrollment history unavailable" />}
      {history.isPending && <div className="section"><LoadingBlock label="Loading enrollment" /></div>}
      {history.isSuccess && <CourseEnrollmentView terms={history.data.terms} courseId={id} />}
    </TrailPage>
  );
}

function CourseEnrollmentView({ terms, courseId }: { terms: TermEnrollment[]; courseId: number }) {
  const bySeq = new Map(terms.map((t) => [t.term_seq, t]));
  const current = terms.find((t) => t.term_status === "Active") ?? [...terms].reverse().find((t) => t.offered);
  const next = terms.find((t) => t.term_status === "Planning");
  const lastYear = (t?: TermEnrollment) => (t ? bySeq.get(t.term_seq - 2) : undefined); // same season, prior year

  const forecast = useQuery({ queryKey: ["course", courseId, "forecast"], queryFn: () => api.courseForecast(courseId) });
  const f = forecast.data;

  const chartData: ChartDatum[] = terms.map((t) => ({
    label: t.term_name,
    termStatus: t.term_status,
    primary: t.seats_taken,
    secondary: t.waitlisted,
    reference: t.offered ? t.capacity : null,
    offered: t.offered,
    fillRate: t.fill_rate,
  }));

  return (
    <>
      <section className="section tiles" aria-label="Key figures">
        {current && (
          <StatTile
            label={`Seats taken · ${current.term_name}`}
            value={current.offered ? fmtInt(current.seats_taken) : "–"}
            sub={current.offered ? `of ${fmtInt(current.capacity)} seats · ${fmtPct(current.fill_rate)} full` : "Not offered this term"}
            change={current.offered ? relativeChange(current.demand, lastYear(current)?.demand) : null}
            changeLabel={`demand vs ${lastYear(current)?.term_name ?? "last year"}`}
          />
        )}
        {current?.offered && (
          <StatTile label={`Waitlisted · ${current.term_name}`} value={fmtInt(current.waitlisted)}
            sub={`${fmtInt(current.dropped)} dropped`} />
        )}
        {next && (
          <StatTile
            label={`Registered so far · ${next.term_name}`}
            value={next.offered ? fmtInt(next.demand) : "–"}
            sub={next.offered ? `${fmtInt(next.sections)} section${next.sections === 1 ? "" : "s"}, ${fmtInt(next.capacity)} seats` : "Not scheduled yet"}
            change={next.offered ? relativeChange(next.demand, lastYear(next)?.demand) : null}
            changeLabel={`vs ${lastYear(next)?.term_name ?? "last year"} final`}
          />
        )}
        {f && (
          <StatTile
            label={`Forecast · ${f.target_term_name}`}
            value={`${fmtInt(Math.round(f.predicted))}`}
            sub={<>80% range {fmtInt(Math.round(f.lower_bound))}–{fmtInt(Math.round(f.upper_bound))} vs {fmtInt(f.capacity)} seats{" "}
              <span style={{ display: "inline-block", marginTop: 4 }}><RiskBadge flag={f.risk_flag} /></span></>}
          />
        )}
      </section>

      <section className="section">
        <EnrollmentChart
          data={chartData}
          title="Enrollment by term"
          description="Seats taken and waitlist per term against section capacity. Gaps are terms the course was not offered."
          primaryLabel="Seats taken"
          secondaryLabel="Waitlisted"
          referenceLabel="Capacity"
        />
      </section>

      <section className="section card">
        <div className="section-head"><h2>Term by term</h2></div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Term</th><th>Status</th><th className="num">Sections</th><th className="num">Capacity</th>
                <th className="num">Seats taken</th><th className="num">Waitlisted</th><th className="num">Dropped</th>
                <th className="num">Fill rate</th><th className="num">Drop rate</th>
              </tr>
            </thead>
            <tbody>
              {[...terms].reverse().map((t) => (
                <tr key={t.term_id} className={t.offered ? undefined : "dim"}>
                  <td>{t.term_name}</td>
                  <td>{termStatusLabel[t.term_status]}</td>
                  {t.offered ? (
                    <>
                      <td className="num">{t.sections}</td>
                      <td className="num">{fmtInt(t.capacity)}</td>
                      <td className="num">{fmtInt(t.seats_taken)}</td>
                      <td className="num">{fmtInt(t.waitlisted)}</td>
                      <td className="num">{fmtInt(t.dropped)}</td>
                      <td className="num">{fmtPct(t.fill_rate)}</td>
                      <td className="num">{fmtPct(t.drop_rate)}</td>
                    </>
                  ) : (
                    <td colSpan={7}>Not offered</td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <SectionsTable courseId={courseId} terms={terms.filter((t) => t.offered)} />
    </>
  );
}

function SectionsTable({ courseId, terms }: { courseId: number; terms: TermEnrollment[] }) {
  const [termId, setTermId] = useState<number | undefined>(undefined);
  const sections = useQuery({
    queryKey: ["course", courseId, "sections", termId ?? "all"],
    queryFn: () => api.courseSections(courseId, termId),
  });

  return (
    <section className="section card">
      <div className="section-head">
        <h2>Sections</h2>
        <label className="muted" style={{ display: "flex", alignItems: "center", gap: 8 }}>
          Term
          <select
            value={termId ?? ""}
            onChange={(e) => setTermId(e.target.value ? Number(e.target.value) : undefined)}
          >
            <option value="">All terms</option>
            {[...terms].reverse().map((t) => (
              <option key={t.term_id} value={t.term_id}>{t.term_name}</option>
            ))}
          </select>
        </label>
      </div>
      {sections.isPending && <LoadingBlock label="Loading sections" />}
      {sections.isError && <ErrorState error={sections.error} />}
      {sections.isSuccess && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Section</th><th>Term</th><th>Instructor</th><th>Mode</th><th>Meets</th><th>Status</th>
                <th className="num">Seats</th><th className="num">Waitlisted</th><th className="num">Fill</th>
              </tr>
            </thead>
            <tbody>
              {sections.data.map((s) => (
                <tr key={s.section_id}>
                  <td><DrillLink to={`/sections/${s.section_id}`}>{s.section_code}</DrillLink></td>
                  <td>{s.term_name}</td>
                  <td>{s.instructor_name}</td>
                  <td>{s.delivery_mode}</td>
                  <td>{s.meeting_pattern}</td>
                  <td>{s.status}</td>
                  <td className="num">{fmtInt(s.seats_taken)} / {fmtInt(s.capacity)}</td>
                  <td className="num">{fmtInt(s.waitlisted)}</td>
                  <td className="num">
                    {fmtPct(s.fill_rate)}
                    {s.seats_taken > s.capacity && <span className="badge warn" style={{ marginLeft: 6 }}>Over</span>}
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
