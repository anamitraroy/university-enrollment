"""Authentication, authorization and personal-data masking against the compose database."""

import pytest

from tests.integration.conftest import PASSWORD, make_user, signed_in_client

pytestmark = pytest.mark.db


@pytest.fixture()
def anonymous(db_available):
    from fastapi.testclient import TestClient

    from app.main import create_app

    return TestClient(create_app())


def test_protected_routes_need_a_session(anonymous):
    r = anonymous.get("/api/v1/terms")
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthenticated"


def test_wrong_password_gives_one_generic_error(anonymous):
    email = make_user("analyst")
    wrong = anonymous.post("/api/v1/auth/login", json={"email": email, "password": "not-the-password!"})
    unknown = anonymous.post("/api/v1/auth/login", json={"email": "nobody@example.edu", "password": "whatever-12345"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]


def test_session_cookie_is_httponly_and_strict(anonymous):
    email = make_user("analyst")
    r = anonymous.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie


def test_state_changes_require_the_csrf_token(admin_client):
    token = admin_client.headers.pop("X-CSRF-Token")
    try:
        r = admin_client.post("/api/v1/forecasts", json={})
        assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_failed"
    finally:
        admin_client.headers["X-CSRF-Token"] = token


def test_lockout_after_repeated_failures(anonymous):
    from app.core.config import get_settings

    email = make_user("analyst")
    for _ in range(get_settings().login_max_failures):
        anonymous.post("/api/v1/auth/login", json={"email": email, "password": "wrong-password-xx"})
    r = anonymous.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 401  # correct password, but the account is locked


def test_temporary_password_must_be_changed_first(db_available):
    client = signed_in_client(make_user("analyst", must_change=True))
    assert client.get("/api/v1/terms").json()["error"]["code"] == "password_change_required"
    r = client.post("/api/v1/auth/change-password",
                    json={"current_password": PASSWORD, "new_password": "short"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "weak_password"
    r = client.post("/api/v1/auth/change-password",
                    json={"current_password": PASSWORD, "new_password": "a-much-better-passphrase"})
    assert r.status_code == 200 and r.json()["user"]["must_change_password"] is False
    assert client.get("/api/v1/terms").status_code == 200


def test_logout_ends_the_session(db_available):
    client = signed_in_client(make_user("analyst"))
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401


def test_analysts_cannot_publish_or_manage_users(analyst_client):
    run_id = analyst_client.post("/api/v1/forecasts", json={}).json()["forecast_run_id"]
    assert analyst_client.post(f"/api/v1/forecasts/{run_id}/publish").status_code == 403
    assert analyst_client.get("/api/v1/users").status_code == 403
    assert analyst_client.get("/api/v1/audit").status_code == 403


def test_roster_is_masked_for_analysts_and_audited_for_admins(admin_client, analyst_client):
    sid = admin_client.get("/api/v1/courses/1/sections").json()[0]["section_id"]
    masked = analyst_client.get(f"/api/v1/sections/{sid}/students").json()
    full = admin_client.get(f"/api/v1/sections/{sid}/students").json()
    assert masked["masked"] is True and full["masked"] is False
    assert all("•••@" in s["email"] for s in masked["students"])
    assert all("•••" not in s["email"] for s in full["students"])
    audit = admin_client.get("/api/v1/audit", params={"limit": 20}).json()
    assert any(a["action"] == "pii.roster_viewed" and a["detail"]["section_id"] == sid for a in audit)


def test_admin_user_lifecycle(admin_client):
    email = f"lifecycle-{__import__('uuid').uuid4().hex[:6]}@example.edu"
    weak = admin_client.post("/api/v1/users", json={"email": email, "full_name": "New Person", "role": "analyst",
                                                    "password": "short"})
    assert weak.status_code == 422
    created = admin_client.post("/api/v1/users", json={"email": email, "full_name": "New Person",
                                                       "role": "analyst", "password": PASSWORD})
    assert created.status_code == 201 and created.json()["must_change_password"] is True
    uid = created.json()["user_id"]
    dup = admin_client.post("/api/v1/users", json={"email": email.upper(), "full_name": "Dup", "role": "analyst",
                                                   "password": PASSWORD})
    assert dup.status_code == 409
    assert admin_client.patch(f"/api/v1/users/{uid}", json={"is_active": False}).json()["is_active"] is False
    me = admin_client.get("/api/v1/auth/me").json()["user"]
    r = admin_client.patch(f"/api/v1/users/{me['user_id']}", json={"role": "analyst"})
    assert r.status_code == 409  # cannot remove your own admin access
