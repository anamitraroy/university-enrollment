import { useEffect } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { api } from "../api/client";
import type { QualityFinding, SectionDetail } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { DrillLink, TrailPage } from "../components/Trail";
import { StatTile } from "../components/StatTile";
import { EmptyState, ErrorState, LoadingBlock } from "../components/States";
import { fmtInt, fmtPct, termStatusLabel } from "../lib/format";
import { NotFoundPage } from "./NotFoundPage";

const SEARCH = [{ label: "Search", to: "/" }];

export function SectionPage() {
  const id = Number(useParams().id);
  const valid = Number.isInteger(id) && id > 0;
  const section = useQuery({ queryKey: ["section", id], queryFn: () => api.section(id), enabled: valid });

  useEffect(() => {
    if (section.data) document.title = `${section.data.section_code} · ${section.data.term_name} · Enrollment Insights`;
  }, [section.data]);

  if (!valid) return <NotFoundPage />;
  if (section.isError) return <TrailPage here="Section" fallback={SEARCH}><ErrorState error={section.error} /></TrailPage>;
  if (section.isPending) return <TrailPage here="Section" fallback={SEARCH}><LoadingBlock label="Loading section" rows={4} /></TrailPage>;

  const s = section.data;
  const repeat = s.enrollment_types["Repeat"] ?? 0;
  return (
    <TrailPage here={`Section ${s.section_code}`}
      fallback={[...SEARCH, { label: `${s.course_code} ${s.course_title}`, to: `/courses/${s.course_id}` }]}>
      <header className="entity-head">
        <div className="entity-code">{s.section_code} · {s.term_name}</div>
        <h1>{s.course_title}</h1>
        <div className="chips">
          <span className="badge accent">{termStatusLabel[s.term_status]}</span>
          <span className="badge">{s.delivery_mode}</span>
          <span className="badge">{s.meeting_pattern}</span>
          <span className="badge">Room {s.room}</span>
          <span className="badge">Section {s.status.toLowerCase()}</span>
        </div>
        <div className="subtle">
          {s.instructor_name}, {s.instructor_rank} · {s.instructor_department}
          {s.instructor_status !== "Active" && <span className="badge warn" style={{ marginLeft: 8 }}>{s.instructor_status}</span>}
        </div>
      </header>

      <section className="section tiles" aria-label="Key figures">
        <StatTile label="Seats taken" value={`${fmtInt(s.seats_taken)} / ${fmtInt(s.capacity)}`}
          sub={`${fmtPct(s.fill_rate)} full · ${fmtInt(s.enrolled)} enrolled, ${fmtInt(s.completed)} completed`} />
        <StatTile label="Waitlisted" value={fmtInt(s.waitlisted)}
          sub={s.seats_taken + s.waitlisted > s.capacity ? "Demand exceeds capacity" : "Room for everyone waiting"} />
        <StatTile label="Dropped" value={fmtInt(s.dropped)} sub={`${fmtPct(s.drop_rate)} drop rate`} />
        <StatTile label="Repeating the course" value={fmtInt(repeat)}
          sub={s.seats_taken ? `${fmtPct(repeat / s.seats_taken)} of seats` : undefined} />
      </section>

      <div className="grid-2 section">
        <Grades s={s} />
        <Programs s={s} />
      </div>

      <Roster sectionId={s.section_id} />
      <Engagement s={s} />
      <DataQuality s={s} />
    </TrailPage>
  );
}

function Grades({ s }: { s: SectionDetail }) {
  const max = Math.max(...s.grades.map((g) => g.n), 1);
  return (
    <section className="card" aria-labelledby="grades-h">
      <div className="section-head"><h2 id="grades-h">Grade distribution</h2></div>
      {s.term_status !== "Closed" ? (
        <EmptyState>Grades appear once the term closes.</EmptyState>
      ) : s.grades.length === 0 ? (
        <EmptyState>No grades recorded.</EmptyState>
      ) : (
        <>
          <div className="hbars">
            {s.grades.map((g) => (
              <div className="hbar" key={g.grade}>
                <span className="hbar-label">{g.grade}</span>
                <span className="hbar-track"><span className="hbar-fill" style={{ width: `${(g.n / max) * 100}%` }} /></span>
                <span className="hbar-value">{g.n}</span>
              </div>
            ))}
          </div>
          <p className="chart-note">Letter grades only. Final scores are excluded: most disagree with their letter grade.</p>
        </>
      )}
    </section>
  );
}

function Programs({ s }: { s: SectionDetail }) {
  const max = Math.max(...s.programs.map((p) => p.n), 1);
  return (
    <section className="card" aria-labelledby="programs-h">
      <div className="section-head"><h2 id="programs-h">Where students come from</h2></div>
      {s.programs.length === 0 ? (
        <EmptyState>No students yet.</EmptyState>
      ) : (
        <div className="hbars">
          {s.programs.map((p) => (
            <div className="hbar wide" key={p.program_id}>
              <DrillLink className="hbar-label" to={`/programs/${p.program_id}`}>{p.program_name}</DrillLink>
              <span className="hbar-track"><span className="hbar-fill" style={{ width: `${(p.n / max) * 100}%` }} /></span>
              <span className="hbar-value">{p.n}</span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function Engagement({ s }: { s: SectionDetail }) {
  return (
    <section className="section card" aria-labelledby="activity-h">
      <div className="section-head"><h2 id="activity-h">Student activity</h2></div>
      {s.activity.length === 0 ? (
        <EmptyState>No activity recorded for this section.</EmptyState>
      ) : (
        <>
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>Activity</th><th className="num">Events</th><th className="num">Students</th>
                  <th className="num">Avg minutes</th><th className="num">Unsuccessful</th></tr>
              </thead>
              <tbody>
                {s.activity.map((a) => (
                  <tr key={a.activity_type}>
                    <td>{a.activity_type.replace(/_/g, " ").toLowerCase()}</td>
                    <td className="num">{fmtInt(a.events)}</td>
                    <td className="num">{fmtInt(a.students)}</td>
                    <td className="num">{fmtInt(a.avg_minutes)}</td>
                    <td className="num">{fmtInt(a.unsuccessful)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="chart-note">
            Indicative only: across the dataset most activity is timestamped outside its section's term dates.
          </p>
        </>
      )}
    </section>
  );
}

function DataQuality({ s }: { s: SectionDetail }) {
  const { isAdmin } = useAuth();
  const all = useMutation({ mutationFn: () => api.exportSectionQuality(s.section_id) });
  const total = s.data_quality.reduce((n, q) => n + q.n, 0);
  return (
    <section className="section card" aria-labelledby="dq-h">
      <div className="section-head">
        <h2 id="dq-h">Data quality</h2>
        {total > 0 && (
          <button type="button" className="button secondary small" disabled={all.isPending} onClick={() => all.mutate()}
            aria-label={`Download all ${fmtInt(total)} findings for this section as .xlsx`}>
            {all.isPending ? "Preparing…" : "Download all (.xlsx)"}
          </button>
        )}
      </div>
      <p className="muted" style={{ marginTop: 0 }}>
        Findings from the latest load for this section, its enrollments and its activity. Download a rule's records,
        or all of them, as an Excel sheet: what the rule saw, then the record
        {isAdmin ? "" : " (student names, emails and numbers are masked)"}.
      </p>
      {all.isError && <div className="form-error" role="alert">{(all.error as Error).message}</div>}
      {s.data_quality.length === 0 ? (
        <EmptyState>No findings.</EmptyState>
      ) : (
        <ul className="dq-list">
          {s.data_quality.map((q) => <Finding key={`${q.rule_code}-${q.entity}`} sectionId={s.section_id} q={q} />)}
        </ul>
      )}
    </section>
  );
}

function Finding({ sectionId, q }: { sectionId: number; q: QualityFinding }) {
  const exporting = useMutation({ mutationFn: () => api.exportSectionQuality(sectionId, q.rule_code) });
  return (
    <li>
      {q.severity === "info" ? <span className="badge">for review</span>
        : <span className={q.action === "corrected" ? "badge accent" : "badge warn"}>{q.action}</span>}
      <span><strong>{fmtInt(q.n)}</strong> × {q.message}</span>
      <code className="muted">{q.rule_code}</code>
      <button type="button" className="button secondary small" disabled={exporting.isPending}
        onClick={() => exporting.mutate()}
        aria-label={`Download the ${fmtInt(q.n)} records for ${q.rule_code} in this section as .xlsx`}>
        {exporting.isPending ? "Preparing…" : "Download .xlsx"}
      </button>
      {exporting.isError && <div className="form-error" role="alert">{(exporting.error as Error).message}</div>}
    </li>
  );
}

function Roster({ sectionId }: { sectionId: number }) {
  const roster = useQuery({ queryKey: ["section", sectionId, "students"], queryFn: () => api.sectionStudents(sectionId) });
  return (
    <section className="section card" aria-labelledby="roster-h">
      <div className="section-head">
        <h2 id="roster-h">Students</h2>
        {roster.data && (
          <span className="muted">
            {roster.data.masked
              ? "Names, emails and student numbers are masked for analysts."
              : "Full details: your view is recorded in the security log."}
          </span>
        )}
      </div>
      {roster.isPending && <LoadingBlock label="Loading students" />}
      {roster.isError && <ErrorState error={roster.error} />}
      {roster.isSuccess && roster.data.students.length === 0 && <EmptyState>No students in this section.</EmptyState>}
      {roster.isSuccess && roster.data.students.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>Student</th><th>Number</th><th>Email</th><th>Program</th><th>Status</th><th>Type</th>
                <th>Grade</th></tr>
            </thead>
            <tbody>
              {roster.data.students.map((st) => (
                <tr key={st.enrollment_id} className={st.enrollment_status === "Dropped" ? "dim" : undefined}>
                  <td>{st.name}</td>
                  <td><code>{st.student_number}</code></td>
                  <td>{st.email}</td>
                  <td>{st.program_name}</td>
                  <td>{st.enrollment_status}</td>
                  <td>{st.enrollment_type}</td>
                  <td>{st.final_grade ?? "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
