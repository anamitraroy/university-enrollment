"""API against the loaded compose database (run with `make test-db` after `make up`)."""

import pytest

pytestmark = pytest.mark.db

pytest.importorskip("fastapi")


@pytest.fixture(scope="module")
def client(admin_client):
    return admin_client


def test_ready_after_load(client):
    r = client.get("/ready")
    assert r.status_code == 200 and r.json()["status"] == "ready"


def test_search_is_typo_tolerant(client):
    names = [x["name"] for x in client.get("/api/v1/search", params={"q": "data scince"}).json()["results"]]
    assert "BS Data Science" in names


def test_search_type_filter(client):
    results = client.get("/api/v1/search", params={"q": "nursing", "type": "program"}).json()["results"]
    assert results and {r["type"] for r in results} == {"program"}


def test_search_totals_count_every_match_beyond_the_limit(client):
    one = client.get("/api/v1/search", params={"type": "program", "limit": 1}).json()
    programs = client.get("/api/v1/search", params={"type": "program", "limit": 50}).json()["results"]
    assert len(one["results"]) == 1 and len(programs) < 50                      # the workbook has fewer than 50
    assert one["totals"]["program"] == len(programs)                            # every one, past the limit of 1
    assert one["totals"]["course"] > 50                                         # whatever the type filter
    assert one["catalog"] == one["totals"]                                      # an empty query is the catalog

    body = client.get("/api/v1/search", params={"q": "data", "limit": 50}).json()
    listed = {t: sum(r["type"] == t for r in body["results"]) for t in ("course", "program")}
    assert len(body["results"]) < 50 and body["totals"] == listed               # same matching rule as the list
    assert body["catalog"] == one["catalog"]                                    # whatever the query


def test_course_history_covers_every_term(client):
    terms = client.get("/api/v1/terms").json()
    history = client.get("/api/v1/courses/1/enrollment").json()["terms"]
    assert [h["term_id"] for h in history] == [t["term_id"] for t in terms]
    for h in history:
        assert h["demand"] == h["seats_taken"] + h["waitlisted"]
        assert h["offered"] or h["capacity"] == 0


def test_course_sections_filter_by_term(client):
    sections = client.get("/api/v1/courses/1/sections").json()
    assert sections
    term_id = sections[0]["term_id"]
    filtered = client.get("/api/v1/courses/1/sections", params={"term_id": term_id}).json()
    assert filtered and {s["term_id"] for s in filtered} == {term_id}


def test_program_detail_and_history(client):
    program = client.get("/api/v1/programs/1").json()
    assert program["department"]["department_code"] and sum(program["students_by_status"].values()) > 0
    assert len(client.get("/api/v1/programs/1/enrollment").json()["terms"]) == 6


def test_program_courses_are_its_departments_and_the_ones_its_students_take(client):
    program = client.get("/api/v1/programs/1").json()
    body = client.get("/api/v1/programs/1/courses").json()
    courses = body["courses"]
    assert body["department_name"] == program["department"]["department_name"]
    own = [c for c in courses if c["in_department"]]
    assert own and all(c["department_name"] == body["department_name"] for c in own)
    assert courses[:len(own)] == own                                       # the department's own first
    assert all(c["students"] > 0 for c in courses if not c["in_department"])   # others only if taken
    assert all(c["students_now"] <= c["students"] for c in courses)
    # the students add up to the program's enrollments, course by course
    total_seats = sum(t["seats_taken"] for t in client.get("/api/v1/programs/1/enrollment").json()["terms"])
    assert sum(c["seats_taken"] for c in courses) == total_seats
    assert client.get("/api/v1/programs/999999/courses").status_code == 404


def test_unknown_course_is_404(client):
    r = client.get("/api/v1/courses/999999")
    assert r.status_code == 404 and r.json()["error"]["message"] == "course 999999 not found"


def test_section_drill_down(client):
    sid = client.get("/api/v1/courses/1/sections").json()[0]["section_id"]
    s = client.get(f"/api/v1/sections/{sid}").json()
    assert s["seats_taken"] == s["enrolled"] + s["completed"]
    assert sum(s["enrollment_types"].values()) == s["seats_taken"]
    if s["term_status"] != "Closed":
        assert s["grades"] == []  # the ETL clears grades on unfinished terms


def test_term_trends_match_course_level_totals(client):
    trends = client.get("/api/v1/trends/terms").json()
    assert len(trends) == 6
    for t in trends:
        assert t["demand"] == t["seats_taken"] + t["waitlisted"]
    depts = client.get("/api/v1/trends/departments").json()
    assert all(len(d["terms"]) == 6 for d in depts)


def test_a_department_drill_down_adds_up_to_its_totals(client):
    depts = client.get("/api/v1/trends/departments").json()
    dept = max(depts, key=lambda d: sum(t["demand"] for t in d["terms"]))
    r = client.get(f"/api/v1/trends/departments/{dept['department_id']}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["department_name"] == dept["department_name"] and body["terms"] == dept["terms"]
    assert body["courses"] and all(len(c["terms"]) == 6 for c in body["courses"])
    for i, total in enumerate(body["terms"]):        # its courses' demand and sections add up to the department's
        assert sum(c["terms"][i]["demand"] for c in body["courses"]) == total["demand"]
        assert sum(c["terms"][i]["sections"] for c in body["courses"]) == total["sections"]
        assert all(c["terms"][i]["offered"] == (c["terms"][i]["sections"] > 0) for c in body["courses"])
    assert client.get("/api/v1/trends/departments/999999").status_code == 404


def test_forecast_run_and_latest(client):
    r = client.post("/api/v1/forecasts", json={})
    assert r.status_code == 201
    run = r.json()
    assert run["status"] == "succeeded" and run["target_term_status"] in ("Planning", "Active")
    assert run["backtest"]["selected"] == run["model_name"]
    assert run["courses"] and all(c["lower_bound"] <= c["predicted"] <= c["upper_bound"] for c in run["courses"])
    latest = client.get("/api/v1/forecasts/latest").json()
    assert latest["forecast_run_id"] == run["forecast_run_id"]


def test_forecast_rejects_closed_term(client):
    closed = next(t for t in client.get("/api/v1/terms").json() if t["status"] == "Closed")
    r = client.post("/api/v1/forecasts", json={"target_term_id": closed["term_id"]})
    assert r.status_code == 422 and "closed" in r.json()["error"]["message"]


def test_ops_endpoints_match_their_response_models(client):
    """A 200 means FastAPI validated the payload against the response model. The database is shared with
    the running stack and the load tests, so this checks shapes, not which batch happens to be newest."""
    s = client.get("/api/v1/ops/summary")
    assert s.status_code == 200, s.text
    body = s.json()
    assert set(body) == {"etl", "data_quality", "outbox", "integration", "forecast", "auth", "lms", "ingest",
                         "assistant"}
    assert body["etl"]["last_success_batch_id"] is not None          # make up has loaded the workbook
    assert set(body["outbox"]["by_status"]) == {"pending", "in_flight", "delivered", "failed"}
    assert body["lms"]["consecutive_failures"] >= 0 and "recent_rejects" not in body["lms"]

    loads = client.get("/api/v1/ops/loads", params={"limit": 3})
    assert loads.status_code == 200, loads.text
    assert loads.json(), "at least one load batch"
    for batch in loads.json():
        assert batch["status"] in ("running", "succeeded", "failed")
        assert min(batch["rows_read"], batch["rows_rejected"], batch["rows_inserted"], batch["rows_updated"]) >= 0

    for rule in body["data_quality"]["rules"]:
        r = client.get(f"/api/v1/ops/data-quality/{rule['rule_code']}", params={"limit": 5})
        assert r.status_code == 200, (rule["rule_code"], r.text)


def test_integration_logs_page_without_gaps_or_overlaps(client):
    """Pages of 5 make up the page of 10. The LMS sync keeps adding rows at the top, so a run that a new row
    shifted is tried again."""
    paths = ("/api/v1/integrations/events?source=all", "/api/v1/integrations/outbox?",
             "/api/v1/integrations/lms/rejects?")
    for path in paths:
        for _ in range(3):
            whole = client.get(f"{path}&limit=10&offset=0").json()
            first, second = (client.get(f"{path}&limit=5&offset={o}").json() for o in (0, 5))
            if first + second == whole:
                break
        assert first + second == whole and len(whole) <= 10, path
