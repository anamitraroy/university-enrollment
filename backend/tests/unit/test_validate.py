import pandas as pd

from app.etl.spec import ENROLLMENTS, PROGRAMS, STUDENTS
from app.etl.validate import validate_table


def _programs(**overrides) -> pd.DataFrame:
    row = {"program_id": 1, "department_id": 1, "program_code": "PRG-001", "program_name": "BS CS",
           "degree_level": "Bachelor", "required_credits": 120, "status": "Active"}
    row.update(overrides)
    return pd.DataFrame([row], dtype=object)


def _rules(issues) -> list[str]:
    return sorted(i.rule_code for i in issues)


def test_valid_row_is_accepted_and_typed():
    df, issues = validate_table(_programs(), PROGRAMS, {"department": {1}})
    assert issues == []
    assert len(df) == 1
    assert df["required_credits"].dtype == "Int64"


def test_required_missing_and_blank_string_rejected():
    df, issues = validate_table(_programs(program_name="   "), PROGRAMS, {"department": {1}})
    assert df.empty
    assert _rules(issues) == ["REQUIRED_MISSING"]
    assert issues[0].action == "rejected" and issues[0].entity_id == 1


def test_bad_type_reports_raw_value():
    _, issues = validate_table(_programs(required_credits="lots"), PROGRAMS, {"department": {1}})
    assert _rules(issues) == ["INVALID_TYPE"]
    assert issues[0].details == {"required_credits": "lots", "row": 0}     # the file row, to find it again


def test_fractional_integer_rejected():
    _, issues = validate_table(_programs(required_credits=12.5), PROGRAMS, {"department": {1}})
    assert _rules(issues) == ["INVALID_TYPE"]


def test_value_not_allowed_and_out_of_range():
    _, issues = validate_table(_programs(degree_level="PhD", required_credits=0), PROGRAMS, {"department": {1}})
    assert _rules(issues) == ["OUT_OF_RANGE", "VALUE_NOT_ALLOWED"]


def test_duplicate_primary_key_rejects_every_copy():
    raw = pd.concat([_programs(), _programs(program_code="PRG-002")], ignore_index=True)
    df, issues = validate_table(raw, PROGRAMS, {"department": {1}})
    assert df.empty
    assert _rules(issues) == ["DUPLICATE_KEY", "DUPLICATE_KEY"]


def test_foreign_key_checked_against_accepted_parents_only():
    df, issues = validate_table(_programs(department_id=2), PROGRAMS, {"department": {1}})
    assert df.empty
    assert _rules(issues) == ["FK_ORPHAN"]


def test_optional_columns_may_be_empty():
    raw = pd.DataFrame([{
        "enrollment_id": 1, "student_id": 1, "section_id": 1, "term_id": 1, "enrollment_status": "Enrolled",
        "enrolled_at": "2026-01-10 09:00", "final_grade": None, "final_score": None, "enrollment_type": "Regular",
    }], dtype=object)
    df, issues = validate_table(raw, ENROLLMENTS, {"student": {1}, "section": {1}, "term": {1}})
    assert issues == []
    assert str(df["enrolled_at"].dt.tz) == "UTC"


def test_students_unique_email():
    base = {"student_number": "S1", "first_name": "A", "last_name": "B", "email": "same@x.edu",
            "program_id": 1, "department_id": 1, "degree_level": "Bachelor", "entry_year": 2024,
            "status": "Active", "study_load": "Full-Time", "cumulative_gpa": 3.1, "credits_completed": 10}
    raw = pd.DataFrame([{**base, "student_id": 1}, {**base, "student_id": 2, "student_number": "S2"}], dtype=object)
    df, issues = validate_table(raw, STUDENTS, {"program": {1}, "department": {1}})
    assert df.empty
    assert {i.details.get("email") for i in issues} == {"same@x.edu"}
