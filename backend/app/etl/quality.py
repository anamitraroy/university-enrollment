"""Business data-quality rules, applied to rows that passed hard validation.

These rows are loaded. Each finding is recorded in etl.dq_issue as either
  corrected  the stored value was fixed (the original stays in raw.source_row), or
  flagged    stored as-is, so analytics and the UI can decide how to treat it.
"""

from dataclasses import dataclass

import pandas as pd

from app.etl.issues import Action, Issue, Severity, from_mask
from app.etl.spec import ENROLLMENTS, INTEGRATION_EVENTS, SECTIONS, STUDENT_ACTIVITY, STUDENTS

SEAT_STATUSES = ("Enrolled", "Completed")
TAKING_STATUSES = (*SEAT_STATUSES, "Waitlisted")   # taking or waiting to take the course; not dropped
ACTIVITY_GRACE_DAYS = 14   # course sites open before the term starts and stay open for final work and grading
OPEN_TERM_STATUSES = ("Active", "Planning")
GRADE_BANDS = {"A": (90, 100), "B": (80, 90), "C": (70, 80), "D": (60, 70), "F": (0, 60)}
REGISTRATION_WINDOW_DAYS = 180   # registration opens a few months ahead; earlier than this is implausible
PART_TIME_MAX_CREDITS = 12
ASYNC_PATTERN = "Online Async"   # no meeting time: can't clash, and only fits online sections


@dataclass(frozen=True)
class Rule:
    code: str
    entity: str
    action: Action
    description: str
    severity: Severity = "warning"   # "info": for review (who takes a course), not a value that looks wrong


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
    Rule("CROSS_COLLEGE_ENROLLMENT", "enrollment", "flagged",
         "For review, not a data error: the student's program is in a different college from the course's "
         "department (e.g. a Health Sciences student in a Computer Science course). Seats and waitlist places "
         "only; dropped enrollments are left out.", "info"),
    Rule("UNDERGRADUATE_IN_GRADUATE_COURSE", "enrollment", "flagged",
         "For review: a Bachelor's student holds a seat or waitlist place in a Graduate course.", "info"),
    Rule("GRADUATE_IN_UNDERGRADUATE_COURSE", "enrollment", "flagged",
         "For review: a Master's or Doctoral student holds a seat or waitlist place in an Undergraduate course.",
         "info"),
    Rule("ENROLLED_IN_CLOSED_TERM", "enrollment", "flagged",
         "Still Enrolled in a Closed term: the status was never finalized (Completed or Dropped). It still counts "
         "as a seat."),
    Rule("ENROLLED_BEFORE_ENTRY_YEAR", "enrollment", "flagged",
         "Enrollment in a term that starts before the student's entry year."),
    Rule("STUDENT_STATUS_CONFLICT", "enrollment", "flagged",
         "A Graduated or Withdrawn student is enrolled or waitlisted in an Active or Planning term, or a student "
         "on Leave is enrolled in the Active term."),
    Rule("REPEAT_WITHOUT_EARLIER_ATTEMPT", "enrollment", "flagged",
         "Marked Repeat, but the student has no earlier enrollment in the course. Only students who entered after "
         "the data's first year are checked, so an earlier attempt can't be missing from the data."),
    Rule("REGULAR_AFTER_COMPLETION", "enrollment", "flagged",
         "Marked Regular, but the student already completed the course in an earlier term (should be Repeat)."),
    Rule("STUDENT_DOUBLE_BOOKED", "enrollment", "flagged",
         "The student holds seats in two sections that meet at the same time in the same term (identical meeting "
         "pattern; asynchronous and cancelled sections left out)."),
    Rule("ENROLLED_LONG_BEFORE_TERM", "enrollment", "flagged",
         f"Registration date more than {REGISTRATION_WINDOW_DAYS} days before the term starts."),
    Rule("WAITLISTED_WITH_FREE_SEATS", "enrollment", "flagged",
         "For review: waitlisted in an Active or Planning term while the section still has free seats.", "info"),
    Rule("SECTION_OVER_CAPACITY", "section", "flagged",
         "Enrolled plus Completed enrollments exceed section capacity (cancelled sections excluded)."),
    Rule("DUPLICATE_SECTION_CODE", "section", "flagged",
         "Same section_code used by two sections in one term that aren't cancelled (a cancelled section's code "
         "may be reused)."),
    Rule("SECTION_STATUS_CONFLICT", "section", "flagged",
         "Section Completed in an unfinished term, or Open in a Closed term."),
    Rule("INACTIVE_COURSE_SCHEDULED", "section", "flagged",
         "Inactive course has a section, not cancelled, in an Active or Planning term."),
    Rule("ROOM_DOUBLE_BOOKED", "section", "flagged",
         "Two sections, in person or hybrid, use the same room at the same time in the same term (identical meeting "
         "pattern; cancelled sections left out)."),
    Rule("INSTRUCTOR_DOUBLE_BOOKED", "section", "flagged",
         "The same instructor teaches two sections at the same time in the same term (identical meeting pattern; "
         "asynchronous and cancelled sections left out)."),
    Rule("ASYNC_PATTERN_ON_IN_PERSON_SECTION", "section", "flagged",
         f"An In Person or Hybrid section has the meeting pattern '{ASYNC_PATTERN}', which has no meeting time."),
    Rule("STUDENT_PROGRAM_MISMATCH", "student", "flagged",
         "Student's department or degree level differs from their program's."),
    Rule("GRADUATED_BELOW_REQUIRED_CREDITS", "student", "flagged",
         "Graduated with fewer credits completed than the program requires."),
    Rule("CREDITS_BELOW_COMPLETED_COURSES", "student", "flagged",
         "credits_completed is lower than the credits of the courses the data shows the student completing in "
         "Closed terms."),
    Rule("PART_TIME_OVERLOAD", "student", "flagged",
         f"For review: a Part-Time student holds seats worth more than {PART_TIME_MAX_CREDITS} credits in one term "
         "(one finding per term).", "info"),
    Rule("ACTIVITY_OUTSIDE_TERM", "student_activity", "flagged",
         f"Activity more than {ACTIVITY_GRACE_DAYS} days before the section's term starts or after it ends "
         "(course sites open a little early and stay open for final work and grading)."),
    Rule("ACTIVITY_WITHOUT_ENROLLMENT", "student_activity", "flagged",
         "Activity for a student with no enrollment in that section."),
    Rule("ABSENT_WITH_DURATION", "student_activity", "flagged",
         "Class attendance marked ABSENT with a duration above zero."),
    Rule("ACTIVITY_BEFORE_ENROLLMENT", "student_activity", "flagged",
         "Activity more than a day before the student registered for the section (often a sign of a wrong "
         "registration date, see ENROLLED_LONG_BEFORE_TERM)."),
    Rule("ACTIVITY_WHILE_WAITLISTED", "student_activity", "flagged",
         "For review: activity in a section where the student is only waitlisted.", "info"),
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
    return from_mask(df, mask, entity=rule.entity, pk=pk, rule_code=code, severity=rule.severity,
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


def _later_than_first(df: pd.DataFrame, keys: list[str], rows: pd.Series) -> pd.Series:
    """True where a row's term starts after the earliest term of the `rows` subset with the same keys."""
    first = df.loc[rows.fillna(False).astype(bool)].groupby(keys)["start_date"].min().rename("_first")
    return df.join(first, on=keys)["_first"].lt(df["start_date"]).fillna(False).astype(bool)


def check_enrollment_records(enr: pd.DataFrame, sections: pd.DataFrame, terms: pd.DataFrame,
                             students: pd.DataFrame) -> list[Issue]:
    """An enrollment against its term, its student's record, the student's other enrollments and its section."""
    pk = ENROLLMENTS.pk
    seats = (enr.loc[enr["enrollment_status"].isin(SEAT_STATUSES).fillna(False).astype(bool)]
             .groupby("section_id").size().rename("section_seats"))
    df = (enr.drop(columns=["term_id"])
          .merge(sections[["section_id", "course_id", "term_id", "capacity", "meeting_pattern"]]
                 .assign(section_status=sections["status"]), on="section_id")
          .merge(terms[["term_id", "status", "start_date"]].rename(columns={"status": "term_status"}), on="term_id")
          .merge(students[["student_id", "entry_year"]].assign(student_status=students["status"]), on="student_id")
          .join(seats, on="section_id"))
    df["section_seats"] = df["section_seats"].fillna(0).astype(int)
    status = df["enrollment_status"]
    seat = status.isin(SEAT_STATUSES).fillna(False).astype(bool)
    live = (df["section_status"] != "Cancelled").fillna(True).astype(bool)
    open_term = df["term_status"].isin(OPEN_TERM_STATUSES)

    issues = _issues(df, (status == "Enrolled") & (df["term_status"] == "Closed"), "ENROLLED_IN_CLOSED_TERM", pk,
                     ("term_id", "term_status", "enrollment_status"))
    issues += _issues(df, df["start_date"].dt.year < df["entry_year"], "ENROLLED_BEFORE_ENTRY_YEAR", pk,
                      ("student_id", "entry_year", "term_id", "start_date"))
    gone = df["student_status"].isin(("Graduated", "Withdrawn")) & status.isin(("Enrolled", "Waitlisted")) & open_term
    on_leave = (df["student_status"] == "Leave") & (status == "Enrolled") & (df["term_status"] == "Active")
    issues += _issues(df, gone | on_leave, "STUDENT_STATUS_CONFLICT", pk,
                      ("student_id", "student_status", "enrollment_status", "term_id", "term_status"))

    keys = ["student_id", "course_id"]
    attempted_earlier = _later_than_first(df, keys, pd.Series(True, index=df.index))
    entered_in_data = df["entry_year"] > terms["start_date"].min().year
    issues += _issues(df, (df["enrollment_type"] == "Repeat") & entered_in_data & ~attempted_earlier,
                      "REPEAT_WITHOUT_EARLIER_ATTEMPT", pk, ("student_id", "course_id", "term_id", "entry_year"))
    completed_earlier = _later_than_first(df, keys, status == "Completed")
    issues += _issues(df, (df["enrollment_type"] == "Regular") & completed_earlier, "REGULAR_AFTER_COMPLETION", pk,
                      ("student_id", "course_id", "term_id", "enrollment_type"))

    timed = seat & live & (df["meeting_pattern"] != ASYNC_PATTERN).fillna(False).astype(bool)
    clash = df.loc[timed].duplicated(subset=["student_id", "term_id", "meeting_pattern"], keep=False)
    issues += _issues(df, clash.reindex(df.index, fill_value=False), "STUDENT_DOUBLE_BOOKED", pk,
                      ("student_id", "term_id", "meeting_pattern", "section_id"))
    early = df["enrolled_at"].dt.tz_convert(None).dt.normalize() < (
        df["start_date"] - pd.Timedelta(days=REGISTRATION_WINDOW_DAYS))
    issues += _issues(df, early, "ENROLLED_LONG_BEFORE_TERM", pk, ("enrolled_at", "term_id", "start_date"))
    free = (status == "Waitlisted") & live & open_term & (df["section_seats"] < df["capacity"])
    issues += _issues(df, free, "WAITLISTED_WITH_FREE_SEATS", pk, ("section_id", "section_seats", "capacity"))
    return issues


def check_enrollment_fit(enr: pd.DataFrame, sections: pd.DataFrame, courses: pd.DataFrame,
                         students: pd.DataFrame, programs: pd.DataFrame, departments: pd.DataFrame) -> list[Issue]:
    """Who takes a course: students from another college, and students at another level of study.
    Not errors: they show where teaching crosses college lines and which students the course levels don't fit."""
    pk = ENROLLMENTS.pk
    college = departments.set_index("department_id")["college_name"]
    course = courses.assign(course_code=courses["subject_code"].astype("string") + " "
                            + courses["course_number"].astype("string"),
                            course_college=courses["department_id"].map(college))
    program = programs.assign(student_college=programs["department_id"].map(college))
    df = (enr.loc[enr["enrollment_status"].isin(TAKING_STATUSES).fillna(False).astype(bool),
                  ["enrollment_id", "student_id", "section_id", "enrollment_status"]]
          .merge(sections[["section_id", "course_id"]], on="section_id")
          .merge(course[["course_id", "course_code", "course_level", "course_college"]], on="course_id")
          .merge(students[["student_id", "program_id", "degree_level"]]
                 .rename(columns={"degree_level": "student_degree_level"}), on="student_id")
          .merge(program[["program_id", "program_code", "student_college"]], on="program_id"))

    issues = _issues(df, df["student_college"] != df["course_college"], "CROSS_COLLEGE_ENROLLMENT", pk,
                     ("student_id", "program_code", "student_college", "course_code", "course_college",
                      "enrollment_status"))
    level = ("student_id", "student_degree_level", "course_code", "course_level", "enrollment_status")
    bachelor = df["student_degree_level"] == "Bachelor"
    issues += _issues(df, bachelor & (df["course_level"] == "Graduate"), "UNDERGRADUATE_IN_GRADUATE_COURSE", pk,
                      level)
    issues += _issues(df, ~bachelor & (df["course_level"] == "Undergraduate"), "GRADUATE_IN_UNDERGRADUATE_COURSE",
                      pk, level)
    return issues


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

    timed = live & (df["meeting_pattern"] != ASYNC_PATTERN).fillna(False).astype(bool)
    in_room = timed & (df["delivery_mode"] != "Online").fillna(False).astype(bool)
    room = df.loc[in_room].duplicated(subset=["room", "term_id", "meeting_pattern"], keep=False)
    issues += _issues(df, room.reindex(df.index, fill_value=False), "ROOM_DOUBLE_BOOKED", pk,
                      ("room", "term_id", "meeting_pattern", "section_code"))
    teacher = df.loc[timed].duplicated(subset=["instructor_id", "term_id", "meeting_pattern"], keep=False)
    issues += _issues(df, teacher.reindex(df.index, fill_value=False), "INSTRUCTOR_DOUBLE_BOOKED", pk,
                      ("instructor_id", "term_id", "meeting_pattern", "section_code"))
    issues += _issues(df, live & (df["delivery_mode"] != "Online") & (df["meeting_pattern"] == ASYNC_PATTERN),
                      "ASYNC_PATTERN_ON_IN_PERSON_SECTION", pk, ("delivery_mode", "meeting_pattern"))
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


def check_student_records(students: pd.DataFrame, programs: pd.DataFrame, enrollments: pd.DataFrame,
                          sections: pd.DataFrame, courses: pd.DataFrame, terms: pd.DataFrame) -> list[Issue]:
    """A student's credits against their program and against the courses the data shows them taking."""
    pk = STUDENTS.pk
    df = students.merge(programs[["program_id", "required_credits"]], on="program_id", how="left")
    issues = _issues(df, (df["status"] == "Graduated") & (df["credits_completed"] < df["required_credits"]),
                     "GRADUATED_BELOW_REQUIRED_CREDITS", pk, ("credits_completed", "required_credits", "program_id"))

    taken = (enrollments[["student_id", "section_id", "enrollment_status"]]
             .merge(sections[["section_id", "course_id", "term_id"]], on="section_id")
             .merge(courses[["course_id", "credits"]], on="course_id")
             .merge(terms[["term_id", "status"]].rename(columns={"status": "term_status"}), on="term_id"))
    done = (taken.loc[(taken["enrollment_status"] == "Completed") & (taken["term_status"] == "Closed")]
            .groupby("student_id")["credits"].sum().rename("credits_in_data"))
    df = df.join(done, on="student_id")
    issues += _issues(df, df["credits_completed"] < df["credits_in_data"], "CREDITS_BELOW_COMPLETED_COURSES", pk,
                      ("credits_completed", "credits_in_data"))

    load = (taken.loc[taken["enrollment_status"].isin(SEAT_STATUSES)]
            .groupby(["student_id", "term_id"])["credits"].sum().rename("term_credits").reset_index()
            .merge(students[["student_id", "study_load"]], on="student_id"))
    issues += _issues(load, (load["study_load"] == "Part-Time") & (load["term_credits"] > PART_TIME_MAX_CREDITS),
                      "PART_TIME_OVERLOAD", pk, ("term_id", "term_credits", "study_load"))
    return issues


def check_activity(activity: pd.DataFrame, sections: pd.DataFrame, terms: pd.DataFrame,
                   enrollments: pd.DataFrame) -> list[Issue]:
    pk = STUDENT_ACTIVITY.pk
    df = (activity.merge(sections[["section_id", "term_id"]], on="section_id")
          .merge(terms[["term_id", "start_date", "end_date"]], on="term_id"))
    day = df["event_at"].dt.tz_convert(None).dt.normalize()
    grace = pd.Timedelta(days=ACTIVITY_GRACE_DAYS)
    outside = (day < df["start_date"] - grace) | (day > df["end_date"] + grace)
    issues = _issues(df, outside, "ACTIVITY_OUTSIDE_TERM", pk, ("event_at", "term_id"))
    enrolled = (enrollments[["student_id", "section_id", "enrolled_at", "enrollment_status"]]
                .drop_duplicates(subset=["student_id", "section_id"]).assign(_enrolled=True))
    df = df.merge(enrolled, on=["student_id", "section_id"], how="left")
    issues += _issues(df, df["_enrolled"].isna(), "ACTIVITY_WITHOUT_ENROLLMENT", pk,
                      ("student_id", "section_id"))
    issues += _issues(df, (df["activity_type"] == "CLASS_ATTENDANCE") & (df["result"] == "ABSENT")
                      & (df["duration_minutes"] > 0), "ABSENT_WITH_DURATION", pk, ("result", "duration_minutes"))
    issues += _issues(df, df["event_at"] < df["enrolled_at"] - pd.Timedelta(days=1), "ACTIVITY_BEFORE_ENROLLMENT", pk,
                      ("event_at", "enrolled_at", "section_id"))
    issues += _issues(df, df["enrollment_status"] == "Waitlisted", "ACTIVITY_WHILE_WAITLISTED", pk,
                      ("student_id", "section_id", "enrollment_status"))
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
    issues += check_enrollment_fit(out["enrollment"], sections, frames["course"], frames["student"],
                                   frames["program"], frames["department"])
    issues += check_sections(sections, frames["course"], terms, out["enrollment"])
    issues += check_enrollment_records(out["enrollment"], sections, terms, frames["student"])
    issues += check_students(frames["student"], frames["program"])
    issues += check_student_records(frames["student"], frames["program"], out["enrollment"], sections,
                                    frames["course"], terms)
    issues += check_activity(frames["student_activity"], sections, terms, out["enrollment"])
    issues += check_integration_events(frames["integration_event"])
    return out, issues
