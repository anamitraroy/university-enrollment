import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { api } from "../api/client";
import type { ProgramCourse, ProgramCourses, ProgramTermEnrollment } from "../api/types";
import { DrillLink, TrailPage } from "../components/Trail";
import { EnrollmentChart, type ChartDatum } from "../components/EnrollmentChart";
import { StatTile } from "../components/StatTile";
import { EmptyState, ErrorState, LoadingBlock } from "../components/States";
import { fmtInt, relativeChange, termStatusLabel } from "../lib/format";
import { NotFoundPage } from "./NotFoundPage";

const SEARCH = [{ label: "Search", to: "/" }];

export function ProgramPage() {
  const id = Number(useParams().id);
  const valid = Number.isInteger(id) && id > 0;

  const program = useQuery({ queryKey: ["program", id], queryFn: () => api.program(id), enabled: valid });
  const history = useQuery({
    queryKey: ["program", id, "enrollment"],
    queryFn: () => api.programEnrollment(id),
    enabled: valid,
  });
  const courses = useQuery({ queryKey: ["program", id, "courses"], queryFn: () => api.programCourses(id),
    enabled: valid });

  useEffect(() => {
    if (program.data) document.title = `${program.data.program_name} · Enrollment Insights`;
  }, [program.data]);

  if (!valid) return <NotFoundPage />;
  if (program.isError) return <TrailPage here="Program" fallback={SEARCH}><ErrorState error={program.error} /></TrailPage>;
  if (program.isPending) return <TrailPage here="Program" fallback={SEARCH}><LoadingBlock label="Loading program" rows={4} /></TrailPage>;

  const p = program.data;
  const totalStudents = Object.values(p.students_by_status).reduce((a, b) => a + b, 0);

  return (
    <TrailPage here={p.program_name} fallback={SEARCH}>
      <header className="entity-head">
        <div className="entity-code">{p.program_code}</div>
        <h1>{p.program_name}</h1>
        <div className="chips">
          <DrillLink className="badge badge-link" to={`/trends/departments/${p.department.department_id}`}
            title={`${p.department.department_name}: trends of every course in the department`}>
            {p.department.department_name}
          </DrillLink>
          <span className="badge">{p.department.college_name}</span>
          <span className="badge">{p.degree_level}</span>
          <span className="badge">{p.required_credits} credits to graduate</span>
          {p.status !== "Active" && <span className="badge warn">{p.status}</span>}
        </div>
      </header>

      <section className="section tiles" aria-label="Students">
        <StatTile label="Students in program" value={fmtInt(totalStudents)}
          sub={Object.entries(p.students_by_status).map(([s, n]) => `${fmtInt(n)} ${s.toLowerCase()}`).join(" · ")} />
        {history.isSuccess && <TermTiles terms={history.data.terms} />}
      </section>

      {history.isError && <ErrorState error={history.error} title="Enrollment history unavailable" />}
      {history.isPending && <div className="section"><LoadingBlock label="Loading enrollment" /></div>}
      {history.isSuccess && <ProgramHistory terms={history.data.terms} />}

      <section className="section card" aria-labelledby="program-courses-h">
        {courses.isPending && <LoadingBlock label="Loading courses" rows={4} />}
        {courses.isError && <ErrorState error={courses.error} title="Courses unavailable" />}
        {courses.isSuccess && <ProgramCourseList data={courses.data} />}
      </section>
    </TrailPage>
  );
}

function TermTiles({ terms }: { terms: ProgramTermEnrollment[] }) {
  const bySeq = new Map(terms.map((t) => [t.term_seq, t]));
  const current = terms.find((t) => t.term_status === "Active") ?? terms[terms.length - 1];
  const next = terms.find((t) => t.term_status === "Planning");
  const prior = (t: ProgramTermEnrollment) => bySeq.get(t.term_seq - 2);
  return (
    <>
      <StatTile
        label={`Students taking courses · ${current.term_name}`}
        value={fmtInt(current.active_students)}
        sub={`${fmtInt(current.seats_taken)} course enrollments, ${fmtInt(current.credit_hours)} credit hours`}
        change={relativeChange(current.active_students, prior(current)?.active_students)}
        changeLabel={`vs ${prior(current)?.term_name ?? "last year"}`}
      />
      {next && (
        <StatTile
          label={`Registered so far · ${next.term_name}`}
          value={fmtInt(next.demand)}
          sub={`${fmtInt(next.waitlisted)} on waitlists`}
          change={relativeChange(next.demand, prior(next)?.demand)}
          changeLabel={`vs ${prior(next)?.term_name ?? "last year"} final`}
        />
      )}
    </>
  );
}

function ProgramHistory({ terms }: { terms: ProgramTermEnrollment[] }) {
  const chartData: ChartDatum[] = terms.map((t) => ({
    label: t.term_name,
    termStatus: t.term_status,
    primary: t.seats_taken,
    secondary: t.waitlisted,
    reference: null,
    offered: true,
  }));

  return (
    <>
      <section className="section">
        <EnrollmentChart
          data={chartData}
          title="Course enrollments by program students"
          description="Seats taken and waitlist entries across all courses, for students in this program."
          primaryLabel="Seats taken"
          secondaryLabel="Waitlisted"
        />
      </section>

      <section className="section card">
        <div className="section-head"><h2>Term by term</h2></div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Term</th><th>Status</th><th className="num">Students</th><th className="num">Seats taken</th>
                <th className="num">Waitlisted</th><th className="num">Dropped</th><th className="num">Credit hours</th>
              </tr>
            </thead>
            <tbody>
              {[...terms].reverse().map((t) => (
                <tr key={t.term_id}>
                  <td>{t.term_name}</td>
                  <td>{termStatusLabel[t.term_status]}</td>
                  <td className="num">{fmtInt(t.active_students)}</td>
                  <td className="num">{fmtInt(t.seats_taken)}</td>
                  <td className="num">{fmtInt(t.waitlisted)}</td>
                  <td className="num">{fmtInt(t.dropped)}</td>
                  <td className="num">{fmtInt(t.credit_hours)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}

/** The program's courses: its department's own, then (collapsed) every other course its students take. */
function ProgramCourseList({ data }: { data: ProgramCourses }) {
  const [showOthers, setShowOthers] = useState(false);
  const own = data.courses.filter((c) => c.in_department);
  const others = data.courses.filter((c) => !c.in_department);
  const now = data.current_term_name;
  return (
    <>
      <div className="section-head">
        <h2 id="program-courses-h">Courses</h2>
        <span className="muted">{fmtInt(own.length)} in {data.department_name} · {fmtInt(others.length)} elsewhere</span>
      </div>
      <p className="muted" style={{ marginTop: 0 }}>
        The data has no curriculum, so a program's courses are its department's courses, plus the other courses its
        students take. <em>Students</em> counts the program's students with a seat or a waitlist place in any term
        {now ? <>; <em>{now}</em>, those in the course this term</> : ""}. Select a course for its enrollment and sections.
      </p>
      {own.length === 0 ? <EmptyState>{data.department_name} has no courses.</EmptyState>
        : <CourseTable courses={own} now={now} label={`${data.department_name} courses`} />}
      {others.length > 0 && (
        <div style={{ marginTop: 16 }}>
          <button type="button" className={`expander-toggle${showOthers ? " open" : ""}`} aria-expanded={showOthers}
            aria-controls="program-other-courses" onClick={() => setShowOthers(!showOthers)}>
            <span aria-hidden="true">▸</span> {showOthers ? "Hide" : "Show"} the {fmtInt(others.length)} other
            course{others.length === 1 ? "" : "s"} its students take
          </button>
          {showOthers && (
            <div id="program-other-courses" style={{ marginTop: 8 }}>
              <CourseTable courses={others} now={now} label="Courses in other departments" showDepartment />
            </div>
          )}
        </div>
      )}
    </>
  );
}

function CourseTable({ courses, now, label, showDepartment = false }: {
  courses: ProgramCourse[]; now: string | null; label: string; showDepartment?: boolean;
}) {
  return (
    <div className="table-wrap">
      <table aria-label={label}>
        <thead>
          <tr>
            <th>Course</th>{showDepartment && <th>Department</th>}<th>Level</th><th className="num">Credits</th>
            <th className="num">Students</th><th className="num">Seats taken</th>
            {now && <th className="num">{now}</th>}
          </tr>
        </thead>
        <tbody>
          {courses.map((c) => (
            <tr key={c.course_id}>
              <td>
                <DrillLink to={`/courses/${c.course_id}`}>{c.code} {c.course_title}</DrillLink>
                {c.status !== "Active" && <span className="badge warn" style={{ marginLeft: 8 }}>{c.status}</span>}
              </td>
              {showDepartment && <td>{c.department_name}</td>}
              <td>{c.course_level}</td>
              <td className="num">{fmtInt(c.credits)}</td>
              <td className="num">{fmtInt(c.students)}</td>
              <td className="num">{fmtInt(c.seats_taken)}</td>
              {now && <td className="num">{fmtInt(c.students_now)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
