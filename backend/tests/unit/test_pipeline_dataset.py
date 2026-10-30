"""End-to-end pipeline on the supplied dataset (no database)."""

from pathlib import Path

import pandas as pd
import pytest

from app.etl.extract import SourceFormatError, read_workbook
from app.etl.pipeline import process


@pytest.fixture(scope="module")
def result(sheets):
    return process(sheets)


def test_every_row_passes_hard_validation(result):
    assert result.rejected_rows == 0
    assert result.stats["enrollment"] == {"read": 5000, "accepted": 5000, "rejected": 0}


def test_known_dataset_issues_are_detected(result):
    counts = {code: v["count"] for code, v in result.issue_counts().items()}
    assert counts["GRADE_IN_OPEN_TERM"] == 887
    assert counts["SECTION_OVER_CAPACITY"] == 11
    assert counts["INACTIVE_COURSE_SCHEDULED"] == 23
    assert counts["DUPLICATE_SECTION_CODE"] == 16
    assert counts["DUPLICATE_COURSE_IN_TERM"] == 48        # two seats in one course; waitlist/drop + seat isn't
    assert counts["ACTIVITY_OUTSIDE_TERM"] == 7013         # more than 14 days outside the term
    assert counts["ENROLLED_AFTER_TERM_END"] > 1500


def test_no_grades_remain_on_unfinished_terms(result):
    enr = result.frames["enrollment"].merge(result.frames["term"][["term_id", "status"]], on="term_id")
    assert enr.loc[enr["status"] != "Closed", "final_grade"].isna().all()


def test_terms_get_season_and_sequence(result):
    terms = result.frames["term"].sort_values("term_seq")
    assert terms["term_name"].tolist()[0] == "Fall 2024"
    assert terms["season"].tolist() == ["Fall", "Spring"] * 3


def test_missing_column_fails_fast(tmp_path: Path, sheets):
    path = tmp_path / "broken.xlsx"
    from app.etl.spec import TABLES

    with pd.ExcelWriter(path) as xw:
        for name, spec in TABLES.items():
            df = sheets[name]
            if name == "course":
                df = df.drop(columns=["credits"])
            df.to_excel(xw, sheet_name=spec.sheet, index=False)
    with pytest.raises(SourceFormatError, match="Courses: missing columns credits"):
        read_workbook(path)
