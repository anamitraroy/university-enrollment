"""LMS event mapping and validation (no database, no network)."""

from datetime import UTC, datetime

from app.integration.lms_sync import lookup_keys, parse_page

STUDENTS = {"STU-100001": 1, "STU-100002": 2}
SECTIONS = {137, 138}


def event(**overrides):
    e = {"id": "lms-evt-1", "type": "CONTENT_VIEW", "outcome": "SUCCESS", "duration_minutes": 12,
         "occurred_at": "2026-10-28T10:00:00+00:00", "user": {"sis_user_id": "STU-100001"},
         "section": {"sis_section_id": "137"}}
    e.update(overrides)
    return e


def test_valid_event_is_mapped_to_core_ids():
    page = parse_page([event()], STUDENTS, SECTIONS)
    assert page.rejects == []
    assert page.rows == [{"external_id": "lms-evt-1", "student_id": 1, "section_id": 137,
                          "event_at": datetime(2026, 10, 28, 10, tzinfo=UTC), "activity_type": "CONTENT_VIEW",
                          "result": "SUCCESS", "duration_minutes": 12}]


def test_naive_and_z_timestamps_are_utc():
    rows = parse_page([event(id="a", occurred_at="2026-10-28T10:00:00Z"),
                       event(id="b", occurred_at="2026-10-28T10:00:00")], STUDENTS, SECTIONS).rows
    assert {r["event_at"] for r in rows} == {datetime(2026, 10, 28, 10, tzinfo=UTC)}


def test_each_kind_of_bad_event_is_rejected_with_a_reason():
    bad = [
        event(id="u", user={"sis_user_id": "STU-999999"}),
        event(id="s", section={"sis_section_id": "999999"}),
        event(id="s2", section={"sis_section_id": "abc"}),
        event(id="t", type="PEER_REVIEW"),
        event(id="o", outcome="MAYBE"),
        event(id="d", duration_minutes=-1),
        event(id="d2", duration_minutes=True),
        event(id="at", occurred_at="yesterday"),
        event(id=None),
        "not an object",
    ]
    page = parse_page(bad, STUDENTS, SECTIONS)
    assert page.rows == []
    reasons = [r["reason"] for r in page.rejects]
    assert reasons[:8] == ["unknown student 'STU-999999'", "unknown section '999999'", "unknown section 'abc'",
                           "unknown activity type 'PEER_REVIEW'", "unknown outcome 'MAYBE'",
                           "invalid duration_minutes -1", "invalid duration_minutes True",
                           "invalid occurred_at 'yesterday'"]
    assert reasons[8:] == ["missing event id", "event is not an object"]
    # Rejects without an id still get a stable key, so a re-delivered page doesn't duplicate them.
    again = parse_page(bad, STUDENTS, SECTIONS)
    assert [r["external_id"] for r in again.rejects] == [r["external_id"] for r in page.rejects]
    assert page.rejects[8]["external_id"].startswith("no-id-")


def test_one_bad_event_does_not_block_the_page():
    page = parse_page([event(id="ok"), event(id="bad", type="X"), event(id="ok2", user={"sis_user_id": "STU-100002"})],
                      STUDENTS, SECTIONS)
    assert [r["external_id"] for r in page.rows] == ["ok", "ok2"]
    assert [r["external_id"] for r in page.rejects] == ["bad"]


def test_lookup_keys_collects_what_the_page_refers_to():
    numbers, sections = lookup_keys([event(), event(user={"sis_user_id": "STU-100002"},
                                                    section={"sis_section_id": "x"}), {"user": "oops"}])
    assert numbers == {"STU-100001", "STU-100002"} and sections == {137}
