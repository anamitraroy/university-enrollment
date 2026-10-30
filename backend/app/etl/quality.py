"""Business data-quality rules, applied to rows that passed hard validation.

These rows are loaded. Each finding is recorded in etl.dq_issue as either
  corrected  the stored value was fixed (the original stays in raw.source_row), or
  flagged    stored as-is, so analytics and the UI can decide how to treat it.
"""

from dataclasses import dataclass

import pandas as pd

from app.etl.issues import Action, Issue, from_mask
from app.etl.spec import ENROLLMENTS, INTEGRATION_EVENTS, SECTIONS, STUDENT_ACTIVITY, STUDENTS

SEAT_STATUSES = ("Enrolled", "Completed")
ACTIVITY_GRACE_DAYS = 14   # course sites open before the term starts and stay open for final work and grading
OPEN_TERM_STATUSES = ("Active", "Planning")
GRADE_BANDS = {"A": (90, 100), "B": (80, 90), "C": (70, 80), "D": (60, 70), "F": (0, 60)}


@dataclass(frozen=True)
class Rule:
    code: str
    entity: str
    action: Action
    description: str


RULES = (
    Rule("ENROLLMENT_TERM_MISMATCH", "enrollment", "corrected",
         "Enrollment term differs from its section's term; the section's term is used."),
    Rule("GRADE_IN_OPEN_TERM", "enrollment", "corrected",
         "Final grade or score recorded for a term that is not Closed; both are cleared."),
    Rule("COMPLETED_IN_OPEN_TERM", "enrollment", "flagged",
         "Enrollment marked Completed in a term that is not Closed."),
    Rule("ENROLLED_AFTER_TERM_END", "enrollment", "flagged", "enrolled_at is after the term's end date."),
    Rule("GRADE_ON_UNFINISHED_ENROLLMENT", "enrollment", "flagged",
         "Final grade present while the enrollment is Enrolled or Waitlisted."),
    Rule("WITHDRAWAL_GRADE_ON_COMPLETED", "enrollment", "flagged",
         "Grade W (withdrawn) on an enrollment marked Completed."),
    Rule("GRADE_SCORE_MISMATCH", "enrollment", "flagged",
         "Letter grade does not match the final score band (A 90+, B 80-89, C 70-79, D 60-69, F <60)."),
    Rule("DUPLICATE_COURSE_IN_TERM", "enrollment", "flagged",
         "Student holds more than one seat (Enrolled or Completed) in the same course in the same term. "
         "A waitlisted or dropped attempt next to the seat, e.g. waitlisted in one section and then enrolled in "
         "another, is normal and not flagged."),
    Rule("SECTION_OVER_CAPACITY", "section", "flagged",
         "Enrolled plus Completed enrollments exceed section capacity (cancelled sections excluded)."),
    Rule("DUPLICATE_SECTION_CODE", "section", "flagged",
         "Same section_code used by two sections in one term that aren't cancelled (a cancelled section's code "
         "may be reused)."),
    Rule("SECTION_STATUS_CONFLICT", "section", "flagged",
         "Section Completed in an unfinished term, or Open in a Closed term."),
    Rule("INACTIVE_COURSE_SCHEDULED", "section", "flagged",
         "Inactive course has a section, not cancelled, in an Active or Planning term."),
    Rule("STUDENT_PROGRAM_MISMATCH", "student", "flagged",
         "Student's department or degree level differs from their program's."),
    Rule("ACTIVITY_OUTSIDE_TERM", "student_activity", "flagged",
         f"Activity more than {ACTIVITY_GRACE_DAYS} days before the section's term starts or after it ends "
         "(course sites open a little early and stay open for final work and grading)."),
    Rule("ACTIVITY_WITHOUT_ENROLLMENT", "student_activity", "flagged",
         "Activity for a student with no enrollment in that section."),
    Rule("INTEGRATION_RESULT_STATUS_MISMATCH", "integration_event", "flagged",
         "SUCCESS without a 2xx status, or a non-SUCCESS result with a 2xx status."),
    Rule("INTEGRATION_TIMESTAMP_ORDER", "integration_event", "flagged",
         "completed_at is before requested_at."),
)
_RULES = {r.code: r for r in RULES}


def _issues(df: pd.DataFrame, mask: pd.Series, code: str, pk: str, cols: tuple[str, ...]) -> list[Issue]:
    rule = _RULES[code]
    mask = mask.fillna(False).astype(bool)
    if not mask.any():
        return []
    return from_mask(df, mask, entity=rule.entity, pk=pk, rule_code=code, severity="warning",
                     action=rule.action, message=rule.description, detail_cols=cols)


def check_enrollments(enr: pd.DataFrame, sections: pd.DataFrame, terms: pd.DataFrame
                      ) -> tuple[pd.DataFrame, list[Issue]]:
    pk = ENROLLMENTS.pk
    issues: list[Issue] = []
    df = enr.merge(sections[["section_id", "course_id"]].assign(section_term_id=sections["term_id"]),
                   on="section_id", how="left")

    mismatch = df["term_id"] != df["section_term_id"]
    issues += _issues(df, mismatch, "ENROLLMENT_TERM_MISMATCH", pk, ("term_id", "section_term_id"))
    df.loc[mismatch.fillna(False), "term_id"] = df.loc[mismatch.fillna(False), "section_term_id"]

    df = df.merge(terms[["term_id", "status", "end_date"]].rename(columns={"status": "term_status"}),
                  on="term_id", how="left")
    open_term = df["term_status"].isin(OPEN_TERM_STATUSES)

    graded_open = open_term & (df["final_grade"].notna() | df["final_score"].notna())
    issues += _issues(df, graded_open, "GRADE_IN_OPEN_TERM", pk, ("term_status", "final_grade", "final_score"))
    df.loc[graded_open, ["final_grade", "final_score"]] = pd.NA

    status = df["enrollment_status"]
    issues += _issues(df, open_term & (status == "Completed"), "COMPLETED_IN_OPEN_TERM", pk,
                      ("term_status", "enrollment_status"))
    after_end = df["enrolled_at"].dt.tz_convert(None).dt.normalize() > df["end_date"]
    issues += _issues(df, after_end, "ENROLLED_AFTER_TERM_END", pk, ("enrolled_at", "end_date"))
    issues += _issues(df, df["final_grade"].notna() & status.isin(("Enrolled", "Waitlisted")),
                      "GRADE_ON_UNFINISHED_ENROLLMENT", pk, ("enrollment_status", "final_grade"))
    issues += _issues(df, (df["final_grade"] == "W") & (status == "Completed"),
                      "WITHDRAWAL_GRADE_ON_COMPLETED", pk, ("enrollment_status", "final_grade"))

    letter = df["final_grade"].str[0]
    low = letter.map({k: v[0] for k, v in GRADE_BANDS.items()})
    high = letter.map({k: v[1] for k, v in GRADE_BANDS.items()})
    score = df["final_score"]
    # Upper bound is exclusive except for A, which includes 100.
    outside = (score < low) | ((score >= high) & (letter != "A")) | (score > 100)
    issues += _issues(df, score.notna() & low.notna() & outside, "GRADE_SCORE_MISMATCH", pk,
                      ("final_grade", "final_score"))

    # Only seats count: waitlisted in one section then enrolled in another, or dropped and re-enrolled, is normal.
    seat = status.isin(SEAT_STATUSES).fillna(False).astype(bool)
    dup = seat & df.loc[seat].duplicated(subset=["student_id", "course_id", "term_id"], keep=False) \
        .reindex(df.index, fill_value=False)
    issues += _issues(df, dup, "DUPLICATE_COURSE_IN_TERM", pk,
                      ("student_id", "course_id", "term_id", "enrollment_status", "section_id"))

    return df[ENROLLMENTS.load_columns].copy(), issues


def check_sections(sections: pd.DataFrame, courses: pd.DataFrame, terms: pd.DataFrame,
                   enrollments: pd.DataFrame) -> list[Issue]:
    pk = SECTIONS.pk
    seats = (enrollments.loc[enrollments["enrollment_status"].isin(SEAT_STATUSES)]
             .groupby("section_id").size().rename("seats_taken"))
    df = (sections.merge(seats, left_on="section_id", right_index=True, how="left")
          .merge(terms[["term_id", "status"]].rename(columns={"status": "term_status"}), on="term_id")
          .merge(courses[["course_id", "status"]].rename(columns={"status": "course_status"}), on="course_id"))
    df["seats_taken"] = df["seats_taken"].fillna(0).astype(int)
    live = (df["status"] != "Cancelled").fillna(True).astype(bool)

    issues = _issues(df, live & (df["seats_taken"] > df["capacity"]), "SECTION_OVER_CAPACITY", pk,
                     ("seats_taken", "capacity"))
    code_twice = df.loc[live].duplicated(subset=["section_code", "term_id"], keep=False)
    issues += _issues(df, live & code_twice.reindex(df.index, fill_value=False), "DUPLICATE_SECTION_CODE", pk,
                      ("section_code", "term_id"))
    conflict = (((df["status"] == "Completed") & (df["term_status"] != "Closed"))
                | ((df["status"] == "Open") & (df["term_status"] == "Closed")))
    issues += _issues(df, conflict, "SECTION_STATUS_CONFLICT", pk, ("status", "term_status"))
    issues += _issues(df, live & (df["course_status"] == "Inactive") & df["term_status"].isin(OPEN_TERM_STATUSES),
                      "INACTIVE_COURSE_SCHEDULED", pk, ("course_id", "term_status"))
    return issues


def check_students(students: pd.DataFrame, programs: pd.DataFrame) -> list[Issue]:
    df = students.merge(
        programs[["program_id", "department_id", "degree_level"]].rename(
            columns={"department_id": "program_department_id", "degree_level": "program_degree_level"}),
        on="program_id")
    mismatch = ((df["department_id"] != df["program_department_id"])
                | (df["degree_level"] != df["program_degree_level"]))
    return _issues(df, mismatch, "STUDENT_PROGRAM_MISMATCH", STUDENTS.pk,
                   ("department_id", "program_department_id", "degree_level", "program_degree_level"))


def check_activity(activity: pd.DataFrame, sections: pd.DataFrame, terms: pd.DataFrame,
                   enrollments: pd.DataFrame) -> list[Issue]:
    pk = STUDENT_ACTIVITY.pk
    df = (activity.merge(sections[["section_id", "term_id"]], on="section_id")
          .merge(terms[["term_id", "start_date", "end_date"]], on="term_id"))
    day = df["event_at"].dt.tz_convert(None).dt.normalize()
    grace = pd.Timedelta(days=ACTIVITY_GRACE_DAYS)
    outside = (day < df["start_date"] - grace) | (day > df["end_date"] + grace)
    issues = _issues(df, outside, "ACTIVITY_OUTSIDE_TERM", pk, ("event_at", "term_id"))
    enrolled = enrollments[["student_id", "section_id"]].drop_duplicates().assign(_enrolled=True)
    df = df.merge(enrolled, on=["student_id", "section_id"], how="left")
    issues += _issues(df, df["_enrolled"].isna(), "ACTIVITY_WITHOUT_ENROLLMENT", pk,
                      ("student_id", "section_id"))
    return issues


def check_integration_events(events: pd.DataFrame) -> list[Issue]:
    pk = INTEGRATION_EVENTS.pk
    is_2xx = events["http_status"].between(200, 299)
    success = events["result"] == "SUCCESS"
    issues = _issues(events, (success & ~is_2xx.fillna(False)) | (~success & is_2xx.fillna(False)),
                     "INTEGRATION_RESULT_STATUS_MISMATCH", pk, ("result", "http_status"))
    issues += _issues(events, events["completed_at"] < events["requested_at"], "INTEGRATION_TIMESTAMP_ORDER",
                      pk, ("requested_at", "completed_at"))
    return issues


def run_quality_rules(frames: dict[str, pd.DataFrame]) -> tuple[dict[str, pd.DataFrame], list[Issue]]:
    """Apply all rules. Returns frames with corrections applied, plus every finding."""
    out = dict(frames)
    terms, sections = frames["term"], frames["section"]

    out["enrollment"], issues = check_enrollments(frames["enrollment"], sections, terms)
    issues += check_sections(sections, frames["course"], terms, out["enrollment"])
    issues += check_students(frames["student"], frames["program"])
    issues += check_activity(frames["student_activity"], sections, terms, out["enrollment"])
    issues += check_integration_events(frames["integration_event"])
    return out, issues
