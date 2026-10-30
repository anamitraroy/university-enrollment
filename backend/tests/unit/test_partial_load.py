"""One data type validated against the stored data (no database: the stored tables are the dataset's frames)."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pandas as pd
import pytest

from app.etl.pipeline import process, typed_current
from app.etl.spec import ENROLLMENTS, TERMS


@pytest.fixture(scope="module")
def full(sheets):
    return process(sheets)


@pytest.fixture()
def current(full):
    return {name: df.copy() for name, df in full.frames.items()}


def _raw(sheets, name, n=1, **changes):
    """n raw rows of a sheet as a file would deliver them, with changes applied to all."""
    df = sheets[name].head(n).copy()
    for col, value in changes.items():
        df[col] = value
    return df


def _codes(result, action=None):
    return {i.rule_code for i in result.issues if action is None or i.action == action}


def test_only_the_uploaded_rows_are_written(sheets, current):
    raw = _raw(sheets, "enrollment", 3, enrollment_type="Audit")
    result = process({"enrollment": raw}, current)
    assert set(result.frames) == {"enrollment"}
    assert sorted(result.frames["enrollment"]["enrollment_id"]) == sorted(raw["enrollment_id"].astype(int))
    assert (result.frames["enrollment"]["enrollment_type"] == "Audit").all()
    assert result.stats == {"enrollment": {"read": 3, "accepted": 3, "rejected": 0}}


def test_parents_are_checked_against_the_stored_tables(sheets, current):
    first = sheets["enrollment"].iloc[0]
    enr = current["enrollment"]
    taken = set(enr.loc[enr["student_id"] == int(first["student_id"]), "section_id"])
    free = int(next(s for s in current["section"]["section_id"] if s not in taken))   # not yet in that section
    raw = pd.concat([_raw(sheets, "enrollment", 1, enrollment_id=900001, section_id=free),
                     _raw(sheets, "enrollment", 1, enrollment_id=900002, section_id=free, student_id=99_999_999)])
    result = process({"enrollment": raw}, current)
    assert result.frames["enrollment"]["enrollment_id"].tolist() == [900001]          # new row, known parents
    orphan = [i for i in result.issues if i.rule_code == "FK_ORPHAN"]
    assert [(i.entity_id, i.details["student_id"]) for i in orphan] == [(900002, 99_999_999)]


def test_a_unique_value_already_stored_for_another_row_is_rejected(sheets, current):
    taken = current["student"]["email"].iloc[1]
    raw = _raw(sheets, "student", 1, student_id=700001, student_number="STU-700001", email=taken)
    result = process({"student": raw}, current)
    assert "student" not in result.frames
    assert [i.details["email"] for i in result.issues if i.rule_code == "DUPLICATE_KEY"] == [taken]


def test_updating_a_row_keeps_its_own_unique_values(sheets, current):
    raw = _raw(sheets, "student", 1, status="Leave")                                 # same id, same email
    result = process({"student": raw}, current)
    assert result.frames["student"]["status"].tolist() == ["Leave"]


def test_an_id_the_running_system_created_is_refused(sheets, current):
    events = current["integration_event"]
    app_row = events.iloc[[0]].assign(integration_event_id=5_000_000, source="app")
    current["integration_event"] = pd.concat([events, app_row], ignore_index=True)
    raw = _raw(sheets, "integration_event", 1, integration_event_id=5_000_000, idempotency_key="k-new")
    result = process({"integration_event": raw}, current)
    assert "integration_event" not in result.frames and "DUPLICATE_KEY" in _codes(result, "rejected")


def test_quality_rules_see_the_whole_dataset(sheets, current, full):
    """The batch's findings describe the data after the load, like a full load's do."""
    result = process({"enrollment": _raw(sheets, "enrollment", 1)}, current)
    flagged = lambda r: sorted((i.rule_code, i.entity_id) for i in r.issues if i.action == "flagged")  # noqa: E731
    assert flagged(result) == flagged(full)


def test_a_correction_to_stored_rows_is_written_too(sheets, current):
    """Moving a section to another term: its stored enrollments get the section's term (a correction rule)."""
    section = current["section"].iloc[0]
    other_term = int(current["term"].loc[current["term"]["term_id"] != section["term_id"], "term_id"].iloc[0])
    raw = sheets["section"].loc[sheets["section"]["section_id"] == section["section_id"]].assign(term_id=other_term)
    result = process({"section": raw}, current)
    moved = current["enrollment"].loc[current["enrollment"]["section_id"] == section["section_id"], "enrollment_id"]
    assert len(moved) and set(result.frames["enrollment"]["enrollment_id"]) >= set(moved)
    assert (result.frames["enrollment"].set_index("enrollment_id").loc[list(moved), "term_id"] == other_term).all()


def test_a_new_earlier_term_renumbers_every_term(sheets, current):
    raw = pd.DataFrame([{"term_id": 99, "term_name": "Spring 2024", "start_date": "2024-01-15",
                         "end_date": "2024-05-10", "status": "Closed"}], index=[2])
    result = process({"term": raw}, current)
    terms = result.frames["term"].sort_values("term_seq")
    assert len(terms) == len(current["term"]) + 1
    assert terms["term_name"].iloc[0] == "Spring 2024" and terms["term_seq"].tolist() == list(range(1, len(terms) + 1))


def test_stored_rows_are_typed_like_validated_rows():
    rows = [(1, 2, 3, 4, "Completed", datetime(2025, 1, 5, 9, tzinfo=UTC), "A", Decimal("93.5"), "Regular")]
    df = typed_current(rows, ENROLLMENTS)
    assert isinstance(df["enrolled_at"].dtype, pd.DatetimeTZDtype) and str(df["enrolled_at"].dt.tz) == "UTC"
    assert df["final_score"].iloc[0] == 93.5
    assert str(df["enrollment_id"].dtype) == "Int64"
    terms = typed_current([(1, "Fall 2024", date(2024, 8, 26), date(2024, 12, 13), "Closed", "Fall", 1)], TERMS)
    assert str(terms["term_seq"].dtype) == "Int64" and terms["start_date"].iloc[0] == pd.Timestamp("2024-08-26")
