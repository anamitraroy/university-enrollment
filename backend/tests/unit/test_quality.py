import pandas as pd

from app.etl.quality import (
    check_activity,
    check_enrollment_fit,
    check_enrollment_records,
    check_enrollments,
    check_sections,
    check_student_records,
)

UTC = "UTC"


def _terms() -> pd.DataFrame:
    return pd.DataFrame({
        "term_id": pd.array([1, 2], dtype="Int64"),
        "status": pd.array(["Closed", "Active"], dtype="string"),
        "start_date": pd.to_datetime(["2025-08-25", "2026-08-24"]),
        "end_date": pd.to_datetime(["2025-12-19", "2026-12-18"]),
    })


def _sections() -> pd.DataFrame:
    return pd.DataFrame({
        "section_id": pd.array([10, 20], dtype="Int64"),
        "course_id": pd.array([100, 100], dtype="Int64"),
        "term_id": pd.array([1, 2], dtype="Int64"),
        "section_code": pd.array(["CS 100-01", "CS 100-01"], dtype="string"),
        "capacity": pd.array([1, 30], dtype="Int64"),
        "status": pd.array(["Completed", "Open"], dtype="string"),
        "instructor_id": pd.array([7, 7], dtype="Int64"),
        "meeting_pattern": pd.array(["MW 10:00-11:15", "MW 10:00-11:15"], dtype="string"),
        "room": pd.array(["ENGR-101", "ENGR-101"], dtype="string"),
        "delivery_mode": pd.array(["In Person", "In Person"], dtype="string"),
    })


def _enrollment(eid, section_id, term_id, status="Completed", grade="A", score=95.0,
                enrolled_at="2025-08-01", student_id=None) -> dict:
    return {"enrollment_id": eid, "student_id": student_id or eid, "section_id": section_id, "term_id": term_id,
            "enrollment_status": status, "enrolled_at": pd.Timestamp(enrolled_at, tz=UTC),
            "final_grade": grade, "final_score": score, "enrollment_type": "Regular"}


def _frame(rows) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    for c in ("enrollment_id", "student_id", "section_id", "term_id"):
        df[c] = df[c].astype("Int64")
    for c in ("enrollment_status", "final_grade", "enrollment_type"):
        df[c] = df[c].astype("string")
    df["final_score"] = df["final_score"].astype("Float64")
    return df


def _codes(issues) -> dict[str, list[int]]:
    out: dict[str, list[int]] = {}
    for i in issues:
        out.setdefault(i.rule_code, []).append(i.entity_id)
    return out


def test_clean_closed_term_enrollment_has_no_findings():
    df, issues = check_enrollments(_frame([_enrollment(1, 10, 1)]), _sections(), _terms())
    assert issues == []
    assert df.loc[0, "final_grade"] == "A"


def test_term_mismatch_corrected_to_section_term():
    df, issues = check_enrollments(_frame([_enrollment(1, 10, 2)]), _sections(), _terms())
    assert "ENROLLMENT_TERM_MISMATCH" in _codes(issues)
    assert df.loc[0, "term_id"] == 1


def test_grade_in_open_term_is_cleared_and_completed_flagged():
    df, issues = check_enrollments(_frame([_enrollment(1, 20, 2, enrolled_at="2026-08-01")]), _sections(), _terms())
    codes = _codes(issues)
    assert codes["GRADE_IN_OPEN_TERM"] == [1]
    assert codes["COMPLETED_IN_OPEN_TERM"] == [1]
    assert pd.isna(df.loc[0, "final_grade"]) and pd.isna(df.loc[0, "final_score"])


def test_grade_score_band_mismatch():
    rows = [_enrollment(1, 10, 1, grade="A", score=65.0),
            _enrollment(2, 10, 1, grade="B+", score=85.0, student_id=2),
            _enrollment(3, 10, 1, grade="A", score=100.0, student_id=3),
            _enrollment(4, 10, 1, grade="W", score=None, student_id=4)]
    _, issues = check_enrollments(_frame(rows), _sections(), _terms())
    assert _codes(issues)["GRADE_SCORE_MISMATCH"] == [1]


def test_late_enrollment_and_duplicate_course():
    rows = [_enrollment(1, 10, 1, enrolled_at="2026-01-05", student_id=7),
            _enrollment(2, 10, 1, student_id=7)]
    _, issues = check_enrollments(_frame(rows), _sections(), _terms())
    codes = _codes(issues)
    assert codes["ENROLLED_AFTER_TERM_END"] == [1]
    assert sorted(codes["DUPLICATE_COURSE_IN_TERM"]) == [1, 2]


def test_section_rules():
    courses = pd.DataFrame({"course_id": pd.array([100], dtype="Int64"),
                            "status": pd.array(["Inactive"], dtype="string")})
    enr = _frame([_enrollment(1, 10, 1), _enrollment(2, 10, 1, student_id=2)])
    codes = _codes(check_sections(_sections(), courses, _terms(), enr))
    assert codes["SECTION_OVER_CAPACITY"] == [10]          # 2 seats, capacity 1
    assert codes["INACTIVE_COURSE_SCHEDULED"] == [20]      # inactive course offered in Active term
    assert "DUPLICATE_SECTION_CODE" not in codes           # same code but different terms


def test_a_waitlisted_or_dropped_attempt_next_to_a_seat_is_not_a_duplicate():
    """Waitlisted in one section, then enrolled in another; or dropped and re-enrolled: normal."""
    sections = pd.concat([_sections(), _sections().iloc[[0]].assign(section_id=pd.array([11], dtype="Int64"),
                                                                    section_code="CS 100-02")], ignore_index=True)
    rows = [_enrollment(1, 10, 1, status="Waitlisted", grade=None, score=None, student_id=7),
            _enrollment(2, 11, 1, student_id=7),
            _enrollment(3, 10, 1, status="Dropped", grade=None, score=None, student_id=8),
            _enrollment(4, 11, 1, student_id=8),
            _enrollment(5, 10, 1, status="Enrolled", grade=None, score=None, student_id=9),   # two seats: flagged
            _enrollment(6, 11, 1, student_id=9)]
    _, issues = check_enrollments(_frame(rows), sections, _terms())
    assert sorted(_codes(issues).get("DUPLICATE_COURSE_IN_TERM", [])) == [5, 6]


def test_cancelled_sections_are_left_out_of_section_rules():
    courses = pd.DataFrame({"course_id": pd.array([100], dtype="Int64"),
                            "status": pd.array(["Inactive"], dtype="string")})
    sections = _sections().assign(status=pd.array(["Cancelled", "Cancelled"], dtype="string"))
    enr = _frame([_enrollment(1, 10, 1), _enrollment(2, 10, 1, student_id=2)])
    assert check_sections(sections, courses, _terms(), enr) == []
    # a cancelled section's code reused by its replacement is not a duplicate
    pair = pd.concat([_sections().iloc[[1]], _sections().iloc[[1]].assign(
        section_id=pd.array([21], dtype="Int64"), status=pd.array(["Cancelled"], dtype="string"))],
        ignore_index=True)
    active = pd.DataFrame({"course_id": pd.array([100], dtype="Int64"), "status": pd.array(["Active"], dtype="string")})
    assert "DUPLICATE_SECTION_CODE" not in _codes(check_sections(pair, active, _terms(), enr))


def test_activity_shortly_before_or_after_the_term_is_not_flagged():
    from app.etl.quality import ACTIVITY_GRACE_DAYS, check_activity

    def event(aid, at):
        return {"activity_id": aid, "student_id": 1, "section_id": 10, "event_at": pd.Timestamp(at, tz=UTC),
                "activity_type": "CONTENT_VIEW", "result": "SUCCESS", "duration_minutes": 5}

    activity = pd.DataFrame([event(1, "2025-08-20"), event(2, "2025-12-30"),       # within the grace period
                             event(3, "2025-07-01"), event(4, "2026-03-01")])      # well outside
    for c in ("activity_id", "student_id", "section_id"):
        activity[c] = activity[c].astype("Int64")
    enr = _frame([_enrollment(1, 10, 1, student_id=1)])
    codes = _codes(check_activity(activity, _sections(), _terms(), enr))
    assert ACTIVITY_GRACE_DAYS == 14 and codes["ACTIVITY_OUTSIDE_TERM"] == [3, 4]


def test_cross_college_and_level_mismatches_are_flagged_for_seats_and_waitlist_only():
    departments = pd.DataFrame({"department_id": [1, 2, 3],
                                "college_name": ["College of Engineering", "College of Engineering",
                                                 "College of Health Sciences"]})
    programs = pd.DataFrame({"program_id": [11, 12, 13], "department_id": [1, 2, 3],
                             "program_code": ["PRG-CS", "PRG-DS", "PRG-NUR"]})
    students = pd.DataFrame({"student_id": [1, 2, 3], "program_id": [11, 12, 13],
                             "degree_level": pd.array(["Bachelor", "Master", "Bachelor"], dtype="string")})
    courses = pd.DataFrame({"course_id": [100, 200], "department_id": [1, 1],
                            "subject_code": ["CS", "CS"], "course_number": [110, 510],
                            "course_level": ["Undergraduate", "Graduate"]})
    sections = pd.DataFrame({"section_id": [10, 20], "course_id": [100, 200]})
    enr = _frame([
        _enrollment(1, 10, 1, student_id=1),                      # CS student, own college, own level
        _enrollment(2, 10, 1, student_id=2),                      # DS (same college) Master's in undergrad course
        _enrollment(3, 10, 1, student_id=3, status="Waitlisted"),  # nursing student waiting for a CS course
        _enrollment(4, 20, 1, student_id=3, status="Dropped"),    # dropped: not taking it
        _enrollment(5, 20, 1, student_id=1, status="Enrolled"),   # Bachelor's student in a graduate course
    ])
    issues = check_enrollment_fit(enr, sections, courses, students, programs, departments)
    assert _codes(issues) == {"CROSS_COLLEGE_ENROLLMENT": [3], "UNDERGRADUATE_IN_GRADUATE_COURSE": [5],
                              "GRADUATE_IN_UNDERGRADUATE_COURSE": [2]}
    cross = next(i for i in issues if i.rule_code == "CROSS_COLLEGE_ENROLLMENT")
    assert cross.details == {"student_id": 3, "program_code": "PRG-NUR",
                             "student_college": "College of Health Sciences",
                             "course_code": "CS 110", "course_college": "College of Engineering",
                             "enrollment_status": "Waitlisted"}


# ---------------------------------------------------------------- records against their context

def _term_frame() -> pd.DataFrame:   # Fall 2024 (Closed), Spring 2025 (Closed), Fall 2026 (Active)
    return pd.DataFrame({"term_id": pd.array([1, 2, 3], dtype="Int64"),
                         "status": pd.array(["Closed", "Closed", "Active"], dtype="string"),
                         "start_date": pd.to_datetime(["2024-08-26", "2025-01-13", "2026-08-24"]),
                         "end_date": pd.to_datetime(["2024-12-13", "2025-05-09", "2026-12-11"])})


def _section_frame() -> pd.DataFrame:
    return pd.DataFrame({
        "section_id": pd.array([10, 11, 20, 30, 31], dtype="Int64"),
        "course_id": pd.array([100, 100, 100, 200, 300], dtype="Int64"),
        "term_id": pd.array([1, 2, 3, 3, 3], dtype="Int64"),
        "section_code": pd.array(["CS 100-01", "CS 100-01", "CS 100-01", "CS 200-01", "CS 300-01"], dtype="string"),
        "instructor_id": pd.array([7, 7, 7, 8, 8], dtype="Int64"),
        "capacity": pd.array([30, 30, 2, 30, 30], dtype="Int64"),
        "meeting_pattern": pd.array(["MW 10:00-11:15", "MW 10:00-11:15", "MW 10:00-11:15", "TR 09:30-10:45",
                                     "TR 09:30-10:45"], dtype="string"),
        "room": pd.array(["ENGR-101", "ENGR-101", "ENGR-101", "SCI-115", "SCI-115"], dtype="string"),
        "delivery_mode": pd.array(["In Person", "In Person", "In Person", "Hybrid", "In Person"], dtype="string"),
        "status": pd.array(["Completed", "Completed", "Open", "Open", "Open"], dtype="string"),
    })


def _student_frame() -> pd.DataFrame:
    return pd.DataFrame({"student_id": pd.array([1, 2, 3, 4], dtype="Int64"), "program_id": [11, 11, 11, 11],
                         "entry_year": pd.array([2024, 2026, 2025, 2025], dtype="Int64"),
                         "status": pd.array(["Active", "Active", "Graduated", "Leave"], dtype="string"),
                         "study_load": pd.array(["Full-Time", "Part-Time", "Full-Time", "Full-Time"], dtype="string"),
                         "credits_completed": pd.array([3, 0, 30, 0], dtype="Int64")})


def test_enrollment_records_against_term_student_history_and_section():
    enr = _frame([
        _enrollment(1, 10, 1, status="Enrolled", student_id=1),                     # never finalized
        _enrollment(2, 10, 1, student_id=2),                                        # before the 2026 entry year
        _enrollment(3, 20, 3, status="Enrolled", grade=None, score=None, student_id=3, enrolled_at="2026-08-01"),
        _enrollment(4, 20, 3, status="Waitlisted", grade=None, score=None, student_id=4, enrolled_at="2026-08-01"),
        _enrollment(5, 11, 2, student_id=1, enrolled_at="2025-01-05"),              # Regular after completing it?
        _enrollment(6, 30, 3, status="Enrolled", grade=None, score=None, student_id=1, enrolled_at="2026-08-01"),
        _enrollment(7, 31, 3, status="Enrolled", grade=None, score=None, student_id=1, enrolled_at="2025-01-01"),
    ])
    enr.loc[enr["enrollment_id"] == 3, "enrollment_type"] = "Repeat"   # entered 2025, never took CS 100 before
    issues = check_enrollment_records(enr, _section_frame(), _term_frame(), _student_frame())
    codes = _codes(issues)
    assert codes["ENROLLED_IN_CLOSED_TERM"] == [1]
    assert codes["ENROLLED_BEFORE_ENTRY_YEAR"] == [2]
    assert codes["STUDENT_STATUS_CONFLICT"] == [3]               # graduated; 4 is on Leave but only waitlisted
    assert codes["REPEAT_WITHOUT_EARLIER_ATTEMPT"] == [3]
    assert "REGULAR_AFTER_COMPLETION" not in codes             # 1's first attempt was Enrolled, not Completed
    assert sorted(codes["STUDENT_DOUBLE_BOOKED"]) == [6, 7]    # two seats at TR 09:30 in the same term
    assert codes["ENROLLED_LONG_BEFORE_TERM"] == [7]           # registered 600 days ahead
    assert codes["WAITLISTED_WITH_FREE_SEATS"] == [4]          # section 20: 2 places, 1 seat taken


def test_waitlist_with_free_seats_and_regular_after_completion():
    enr = _frame([_enrollment(1, 10, 1, student_id=1),
                  _enrollment(2, 20, 3, status="Waitlisted", grade=None, score=None, student_id=1,
                              enrolled_at="2026-08-01")])
    codes = _codes(check_enrollment_records(enr, _section_frame(), _term_frame(), _student_frame()))
    assert codes["REGULAR_AFTER_COMPLETION"] == [2] and codes["WAITLISTED_WITH_FREE_SEATS"] == [2]
    rules = {i.rule_code: i for i in check_enrollment_records(enr, _section_frame(), _term_frame(),
                                                              _student_frame())}
    assert rules["WAITLISTED_WITH_FREE_SEATS"].severity == "info"


def test_room_instructor_and_async_conflicts_between_sections():
    sections = _section_frame()
    sections.loc[sections["section_id"] == 20, "meeting_pattern"] = "Online Async"
    courses = pd.DataFrame({"course_id": pd.array([100, 200, 300], dtype="Int64"),
                            "status": pd.array(["Active"] * 3, dtype="string")})
    enr = _frame([_enrollment(1, 10, 1)])
    codes = _codes(check_sections(sections, courses, _term_frame(), enr))
    assert sorted(codes["ROOM_DOUBLE_BOOKED"]) == [30, 31]          # same room and time, hybrid and in person
    assert sorted(codes["INSTRUCTOR_DOUBLE_BOOKED"]) == [30, 31]
    assert codes["ASYNC_PATTERN_ON_IN_PERSON_SECTION"] == [20]
    # 10 and 11 share room, instructor and time, but in different terms


def test_student_credit_rules():
    students = _student_frame()
    programs = pd.DataFrame({"program_id": [11], "required_credits": pd.array([120], dtype="Int64")})
    courses = pd.DataFrame({"course_id": pd.array([100, 200, 300], dtype="Int64"),
                            "credits": pd.array([4, 7, 7], dtype="Int64")})
    enr = _frame([_enrollment(1, 10, 1, student_id=1),                       # 4 credits completed; record says 3
                  _enrollment(2, 30, 3, status="Enrolled", grade=None, score=None, student_id=2),
                  _enrollment(3, 31, 3, status="Enrolled", grade=None, score=None, student_id=2)])
    issues = check_student_records(students, programs, enr, _section_frame(), courses, _term_frame())
    codes = _codes(issues)
    assert codes == {"GRADUATED_BELOW_REQUIRED_CREDITS": [3], "CREDITS_BELOW_COMPLETED_COURSES": [1],
                     "PART_TIME_OVERLOAD": [2]}                            # 14 credits, part-time
    overload = next(i for i in issues if i.rule_code == "PART_TIME_OVERLOAD")
    assert overload.details == {"term_id": 3, "term_credits": 14, "study_load": "Part-Time"}
    assert overload.severity == "info"


def test_activity_against_its_enrollment():
    enr = _frame([_enrollment(1, 20, 3, status="Waitlisted", grade=None, score=None, student_id=1,
                              enrolled_at="2026-08-20"),
                  _enrollment(2, 30, 3, status="Enrolled", grade=None, score=None, student_id=2,
                              enrolled_at="2026-08-01")])
    activity = pd.DataFrame({
        "activity_id": pd.array([1, 2, 3], dtype="Int64"), "student_id": pd.array([1, 2, 2], dtype="Int64"),
        "section_id": pd.array([20, 30, 30], dtype="Int64"),
        "event_at": pd.to_datetime(["2026-08-25", "2026-07-01", "2026-09-01"]).tz_localize(UTC),
        "activity_type": pd.array(["CONTENT_VIEW", "LMS_LOGIN", "CLASS_ATTENDANCE"], dtype="string"),
        "result": pd.array(["SUCCESS", "SUCCESS", "ABSENT"], dtype="string"),
        "duration_minutes": pd.array([10, 5, 50], dtype="Int64")})
    codes = _codes(check_activity(activity, _section_frame(), _term_frame(), enr))
    assert codes["ACTIVITY_WHILE_WAITLISTED"] == [1]
    assert codes["ACTIVITY_BEFORE_ENROLLMENT"] == [2]   # a month before registering
    assert codes["ABSENT_WITH_DURATION"] == [3]
