"""API against the loaded compose database (run with `make test-db` after `make up`)."""

import pytest

pytestmark = pytest.mark.db

pytest.importorskip("fastapi")
psycopg = pytest.importorskip("psycopg")
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture(scope="module")
def client():
    from app.core.config import get_settings
    from app.main import create_app

    try:
        psycopg.connect(get_settings().psycopg_dsn, connect_timeout=3).close()
    except psycopg.OperationalError as exc:
        pytest.skip(f"database not reachable: {exc}")
    return TestClient(create_app())


def test_ready_after_load(client):
    r = client.get("/ready")
    assert r.status_code == 200 and r.json()["status"] == "ready"


def test_search_is_typo_tolerant(client):
    names = [x["name"] for x in client.get("/api/v1/search", params={"q": "data scince"}).json()["results"]]
    assert "BS Data Science" in names


def test_search_type_filter(client):
    results = client.get("/api/v1/search", params={"q": "nursing", "type": "program"}).json()["results"]
    assert results and {r["type"] for r in results} == {"program"}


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
