import pandas as pd

from app.etl.quality import check_enrollments, check_sections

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
