"""Excel export of a data-quality rule's records, against the compose database."""

import io

import pytest

pytestmark = pytest.mark.db


def _sheet(response):
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(response.content))
    ws = wb.worksheets[0]                                  # one sheet per kind of record, then "About"
    header = [c.value for c in ws[1]]
    return wb, [dict(zip(header, [c.value for c in row], strict=True)) for row in ws.iter_rows(min_row=2)]


def _rules(client):
    return {r["rule_code"]: r for r in client.get("/api/v1/ops/summary").json()["data_quality"]["rules"]}


def test_every_finding_of_a_rule_is_exported_with_its_record(analyst_client):
    rules = _rules(analyst_client)
    if not rules:
        pytest.skip("the latest load has no findings")
    code, rule = max(rules.items(), key=lambda kv: kv[1]["findings"])
    r = analyst_client.get(f"/api/v1/ops/data-quality/{code}/export")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.spreadsheetml")
    assert f"data-quality-{code.lower().replace('_', '-')}-batch-" in r.headers["content-disposition"]
    wb, rows = _sheet(r)
    assert len(rows) == rule["findings"] and len(wb.sheetnames) == 2 and wb.sheetnames[-1] == "About"
    assert all(row["rule"] == code for row in rows)
    stored = [row for row in rows if row["values below are"] == "the record as stored now"]
    assert stored and all(row["id"] is not None for row in stored)
    about = {k.value: v.value for k, v in wb["About"].iter_rows()}
    assert about["Rules"] == code and about["Times"] == "UTC"


def test_student_details_are_masked_for_analysts_and_audited_for_admins(admin_client, analyst_client):
    from sqlalchemy import text

    from app.db import get_engine

    with get_engine().connect() as conn:            # a finding about a student, so the personal columns appear
        batch = conn.execute(text("SELECT load_batch_id FROM etl.load_batch WHERE status = 'succeeded' "
                                  "ORDER BY finished_at DESC LIMIT 1")).scalar_one()
        student = conn.execute(text("SELECT student_id, email FROM core.students ORDER BY student_id LIMIT 1")).one()
        conn.execute(text("INSERT INTO etl.dq_issue (load_batch_id, rule_code, severity, action, entity, entity_id, "
                          "message, details) VALUES (:b, 'PYTEST_EXPORT', 'warning', 'flagged', 'student', :s, "
                          "'pytest', CAST(:d AS jsonb))"),
                     {"b": batch, "s": student.student_id, "d": '{"note": "=HYPERLINK(\\"x\\")"}'})
        conn.commit()
    try:
        _, [masked] = _sheet(analyst_client.get("/api/v1/ops/data-quality/PYTEST_EXPORT/export"))
        assert masked["email"] != student.email and "•••" in masked["email"]
        assert masked["note (at load)"].startswith("=HYPERLINK")              # kept as text, not a formula
        _, [full] = _sheet(admin_client.get("/api/v1/ops/data-quality/PYTEST_EXPORT/export"))
        assert full["email"] == student.email
        actions = [a["action"] for a in admin_client.get("/api/v1/audit?limit=20").json()
                   if (a.get("detail") or {}).get("rule") == "PYTEST_EXPORT"]
        assert "pii.quality_exported" in actions and "ops.quality_exported" in actions
    finally:
        with get_engine().connect() as conn:
            conn.execute(text("DELETE FROM etl.dq_issue WHERE rule_code = 'PYTEST_EXPORT'"))
            conn.execute(text("DELETE FROM auth.audit_log WHERE detail ->> 'rule' = 'PYTEST_EXPORT'"))
            conn.commit()


def test_a_rule_without_findings_is_404(analyst_client):
    r = analyst_client.get("/api/v1/ops/data-quality/NO_SUCH_RULE/export")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"


def test_a_load_drill_down_shows_each_rejected_row_as_it_was_in_the_file(admin_client, analyst_client, tmp_path):
    """A one-type upload with a bad row: the load's detail counts it, its findings give the file row and its
    values, and the export has them too."""
    import csv

    from sqlalchemy import text

    from app.db import get_engine
    from app.etl.run import load_file

    path = tmp_path / "pytest-bad.csv"
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["enrollment_id", "student_id", "section_id", "term_id", "enrollment_status", "enrolled_at",
                    "final_grade", "final_score", "enrollment_type"])
        w.writerow([990001, 99_999_999, 1, 1, "Enrolled", "2026-08-20", "", "", "Regular"])   # no such student
        w.writerow([990002, 1, 1, 1, "Maybe", "2026-08-20", "", "", "Regular"])               # not a status
    outcome = load_file(path, source_name="pytest-bad.csv", data_type="enrollment")
    try:
        assert outcome.status == "succeeded" and outcome.batch_id
        detail = analyst_client.get(f"/api/v1/ops/loads/{outcome.batch_id}").json()
        assert detail["batch"]["scope"] == "enrollment" and detail["batch"]["rows_rejected"] == 2
        assert detail["tables"][0]["table"] == "enrollment" and detail["tables"][0]["rejected"] == 2
        rejected = {r["rule_code"] for r in detail["rules"] if r["action"] == "rejected"}
        assert {"FK_ORPHAN", "VALUE_NOT_ALLOWED"} <= rejected

        findings = analyst_client.get(f"/api/v1/ops/loads/{outcome.batch_id}/findings?action=rejected").json()
        by_rule = {f["rule_code"]: f for f in findings if f["from_load_batch"] is None}
        assert by_rule["FK_ORPHAN"]["file_row"] == 2 and by_rule["FK_ORPHAN"]["file_values"]["student_id"] == "99999999"
        assert by_rule["VALUE_NOT_ALLOWED"]["file_row"] == 3
        assert by_rule["VALUE_NOT_ALLOWED"]["file_values"]["enrollment_status"] == "Maybe"

        r = admin_client.get(f"/api/v1/ops/loads/{outcome.batch_id}/export?action=rejected")
        assert r.status_code == 200 and f"load-rejected-batch-{outcome.batch_id}" in r.headers["content-disposition"]
        _, rows = _sheet(r)
        mine = [row for row in rows if row["id"] in (990001, 990002)]
        # one row can break several rules (990002 may also repeat a stored student-section pair): one line each,
        # all pointing at the same file row
        assert {row["id"]: row["file row"] for row in mine} == {990001: 2, 990002: 3}
        assert all(row["values below are"].startswith("the row in the file") for row in mine)
        assert analyst_client.get("/api/v1/ops/loads/999999999").status_code == 404
    finally:
        with get_engine().connect() as conn:
            conn.execute(text("DELETE FROM etl.load_batch WHERE source_file = 'pytest-bad.csv'"))
            conn.execute(text("SELECT analytics.refresh_all()"))
            conn.commit()


def test_a_sections_findings_are_exported_as_on_its_page(analyst_client):
    import openpyxl
    from sqlalchemy import text

    from app.db import get_engine

    with get_engine().connect() as conn:            # the section with the most findings on itself and its rows
        section_id = conn.execute(text("""
            SELECT e.section_id FROM etl.dq_issue q JOIN core.enrollments e ON e.enrollment_id = q.entity_id
            WHERE q.entity = 'enrollment' AND q.load_batch_id = (SELECT load_batch_id FROM etl.load_batch
                  WHERE status = 'succeeded' ORDER BY finished_at DESC LIMIT 1)
            GROUP BY 1 ORDER BY count(*) DESC LIMIT 1""")).scalar()
    if section_id is None:
        pytest.skip("the latest load has no enrollment findings")
    page = analyst_client.get(f"/api/v1/sections/{section_id}").json()
    counts = {q["rule_code"]: q["n"] for q in page["data_quality"]}

    r = analyst_client.get(f"/api/v1/sections/{section_id}/data-quality/export")
    assert r.status_code == 200, r.text
    assert f"section-{page['section_code'].lower().replace(' ', '-')}" in r.headers["content-disposition"]
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    exported: dict[str, int] = {}
    for ws in wb.worksheets[:-1]:
        for row in ws.iter_rows(min_row=2, values_only=True):
            exported[row[0]] = exported.get(row[0], 0) + 1
    assert exported == counts                                   # every finding the page counts, and no others
    about = {k.value: v.value for k, v in wb["About"].iter_rows()}
    assert page["section_code"] in about["Section"]

    code = max(counts, key=lambda c: counts[c])
    one = analyst_client.get(f"/api/v1/sections/{section_id}/data-quality/export", params={"rule": code})
    _, rows = _sheet(one)
    assert one.status_code == 200 and len(rows) == counts[code] and {x["rule"] for x in rows} == {code}

    assert analyst_client.get("/api/v1/sections/999999/data-quality/export").status_code == 404
    assert analyst_client.get(f"/api/v1/sections/{section_id}/data-quality/export",
                              params={"rule": "NO_SUCH_RULE"}).status_code == 404
