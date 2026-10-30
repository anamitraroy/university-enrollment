"""Reading uploads: a full workbook, or one data type as CSV or XLSX; forgiving names, clear errors."""

from pathlib import Path

import pandas as pd
import pytest

from app.etl.extract import SourceFormatError
from app.etl.sources import WORKBOOK, read_source, resolve_data_type
from app.etl.spec import TABLES

ENROLLMENT_HEADER = ("enrollment_id,student_id,section_id,term_id,enrollment_status,enrolled_at,final_grade,"
                     "final_score,enrollment_type")


def _csv(tmp_path: Path, text: str, name: str = "enrollments.csv", encoding: str = "utf-8") -> Path:
    path = tmp_path / name
    path.write_bytes(text.encode(encoding))
    return path


def test_data_types_resolve_from_labels_sheets_and_folders():
    assert resolve_data_type("Enrollments") == "enrollment"
    assert resolve_data_type("course-sections") == "section"
    assert resolve_data_type("Course_Sections") == resolve_data_type("sections") == "section"
    assert resolve_data_type("student activity") == "student_activity"
    assert resolve_data_type("workbook") == WORKBOOK
    assert resolve_data_type("grades") is None and resolve_data_type(None) is None


def test_a_csv_of_one_data_type(tmp_path):
    path = _csv(tmp_path, ENROLLMENT_HEADER + "\n1,2,3,4,Enrolled,2026-08-20 10:00:00,,,Regular\n\n")
    frames = read_source(path, "enrollment")
    df = frames["enrollment"]
    assert list(frames) == ["enrollment"] and len(df) == 1 and df.index.tolist() == [2]   # file row number
    assert pd.isna(df.loc[2, "final_grade"])                                            # empty cell = missing


def test_headers_ignore_case_spaces_and_extra_columns(tmp_path):
    header = ENROLLMENT_HEADER.replace("enrollment_id", "Enrollment ID").replace("final_grade", "FINAL GRADE")
    path = _csv(tmp_path, header + ",Notes\n1,2,3,4,Enrolled,2026-08-20,,,Regular,ok\n")
    df = read_source(path, "enrollment")["enrollment"]
    assert {"enrollment_id", "final_grade", "Notes"} <= set(df.columns)


def test_semicolon_csv_and_windows_encoding(tmp_path):
    header = "department_id;department_code;department_name;college_name"
    path = _csv(tmp_path, f"{header}\n9;ARTH;Art History;Faculté des Arts\n", "d.csv", encoding="cp1252")
    df = read_source(path, "department")["department"]
    assert df.loc[2, "college_name"] == "Faculté des Arts"


def test_missing_column_names_the_closest_header(tmp_path):
    path = _csv(tmp_path, ENROLLMENT_HEADER.replace("enrolled_at", "enroled_at") + "\n")
    with pytest.raises(SourceFormatError, match=r"missing columns enrolled_at \(closest found: 'enroled_at'\)"):
        read_source(path, "enrollment")


def test_a_full_workbook_must_be_xlsx(tmp_path):
    with pytest.raises(SourceFormatError, match="full workbook must be an .xlsx"):
        read_source(_csv(tmp_path, ENROLLMENT_HEADER + "\n"), WORKBOOK)
    with pytest.raises(SourceFormatError, match="can be a .csv or .xlsx"):
        read_source(_csv(tmp_path, "x", name="enrollments.txt"), "enrollment")


def test_xlsx_of_one_type_uses_its_sheet_or_its_only_sheet(tmp_path, sheets):
    one = tmp_path / "one.xlsx"
    sheets["course"].to_excel(one, sheet_name="Whatever", index=False)
    assert len(read_source(one, "course")["course"]) == len(sheets["course"])

    several = tmp_path / "several.xlsx"
    with pd.ExcelWriter(several) as xw:
        sheets["course"].to_excel(xw, sheet_name="courses", index=False)          # matched despite the case
        sheets["term"].to_excel(xw, sheet_name="Terms", index=False)
    assert len(read_source(several, "course")["course"]) == len(sheets["course"])
    with pytest.raises(SourceFormatError, match="name the one to load 'Enrollments'"):
        read_source(several, "enrollment")


def test_workbook_sheet_names_are_matched_forgivingly_and_misses_suggested(tmp_path, sheets):
    path = tmp_path / "renamed.xlsx"
    with pd.ExcelWriter(path) as xw:
        for name, spec in TABLES.items():
            sheet = {"section": "course sections", "term": "TERMS", "enrollment": "Enrolments"}.get(name, spec.sheet)
            sheets[name].to_excel(xw, sheet_name=sheet, index=False)
    with pytest.raises(SourceFormatError, match=r"missing sheets: Enrollments \(closest found: 'Enrolments'\)"):
        read_source(path, WORKBOOK)


def test_unreadable_files_are_reported(tmp_path):
    fake = tmp_path / "fake.xlsx"
    fake.write_bytes(b"PK\x03\x04 not a workbook")
    with pytest.raises(SourceFormatError, match="not a readable Excel workbook"):
        read_source(fake, "course")
