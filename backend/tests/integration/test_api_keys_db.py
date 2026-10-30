"""API keys against the compose database: creation, use as a Bearer token, scopes, and revocation."""

import pytest

from tests.integration.conftest import make_user, signed_in_client

pytestmark = pytest.mark.db


@pytest.fixture(scope="module")
def bare(db_available):
    """A client with no cookies: everything it does is authenticated by the Authorization header."""
    from fastapi.testclient import TestClient

    from app.main import create_app

    return TestClient(create_app())


def _key(client, scope="read", name="pytest key", days=7):
    r = client.post("/api/v1/api-keys", json={"name": name, "scope": scope, "expires_in_days": days})
    assert r.status_code == 201, r.text
    body = r.json()
    return body["key"], body["api_key"]


def _bearer(key):
    return {"Authorization": f"Bearer {key}"}


def _some_section(client):
    for course in client.get("/api/v1/search", params={"type": "course", "limit": 50}).json()["results"]:
        sections = client.get(f"/api/v1/courses/{course['id']}/sections").json()
        if sections:
            return sections[0]["section_id"]
    raise AssertionError("no course has sections: is the data loaded?")


def test_a_key_is_shown_once_and_listed_by_prefix(analyst_client):
    key, row = _key(analyst_client)
    assert key.startswith(row["prefix"] + "_") and row["scope"] == "read" and row["is_active"]
    listed = analyst_client.get("/api/v1/api-keys").json()
    assert any(k["api_key_id"] == row["api_key_id"] for k in listed)
    assert key not in str(listed)                                     # the secret is never returned again


def test_read_key_reads_without_a_session_or_csrf_token(analyst_client, bare):
    key, row = _key(analyst_client)
    who = bare.get("/api/v1/auth/whoami", headers=_bearer(key))
    assert who.status_code == 200, who.text
    assert who.json()["auth"] == "api_key" and who.json()["api_key_prefix"] == row["prefix"]
    assert bare.get("/api/v1/search", params={"q": "data"}, headers=_bearer(key)).status_code == 200
    assert bare.get("/api/v1/trends/terms", headers=_bearer(key)).status_code == 200
    used = [k for k in analyst_client.get("/api/v1/api-keys").json() if k["api_key_id"] == row["api_key_id"]][0]
    assert used["last_used_at"] is not None


def test_read_key_cannot_write_and_write_key_can(analyst_client, bare):
    read, _ = _key(analyst_client, "read")
    r = bare.post("/api/v1/forecasts", json={}, headers=_bearer(read))
    assert r.status_code == 403 and r.json()["error"]["code"] == "insufficient_scope"
    write, _ = _key(analyst_client, "write")
    r = bare.post("/api/v1/forecasts", json={}, headers=_bearer(write))   # no CSRF token needed
    assert r.status_code == 201, r.text


def test_a_key_has_its_owners_role(analyst_client, bare):
    write, _ = _key(analyst_client, "write")
    run = bare.get("/api/v1/forecasts/latest", headers=_bearer(write)).json()["forecast_run_id"]
    r = bare.post(f"/api/v1/forecasts/{run}/publish", headers=_bearer(write))
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"   # publishing is admin-only
    section = _some_section(analyst_client)
    roster = bare.get(f"/api/v1/sections/{section}/students", headers=_bearer(write)).json()
    assert roster["masked"] is True                                   # analysts' keys see masked data too


def test_keys_cannot_manage_keys_users_or_the_audit_log(admin_client, bare):
    key, _ = _key(admin_client, "write")
    for method, path in [("get", "/api/v1/api-keys"), ("post", "/api/v1/api-keys"), ("get", "/api/v1/users"),
                         ("get", "/api/v1/audit"), ("get", "/api/v1/auth/me"), ("post", "/api/v1/auth/logout")]:
        r = getattr(bare, method)(path, headers=_bearer(key), **({"json": {}} if method == "post" else {}))
        assert r.status_code == 403 and r.json()["error"]["code"] == "session_required", (path, r.text)


@pytest.mark.parametrize("header", ["Bearer eik_nope", "Bearer " + "eik_AbCd2345_" + "x" * 43, "Basic abc", "Bearer"])
def test_bad_credentials_are_401_and_never_fall_back_to_a_cookie(admin_client, header):
    # admin_client carries a valid session cookie: an Authorization header must still win.
    r = admin_client.get("/api/v1/terms", headers={"Authorization": header})
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_api_key"


def test_revoked_key_stops_working_at_once(analyst_client, bare):
    key, row = _key(analyst_client)
    assert bare.get("/api/v1/terms", headers=_bearer(key)).status_code == 200
    r = analyst_client.post(f"/api/v1/api-keys/{row['api_key_id']}/revoke")
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert bare.get("/api/v1/terms", headers=_bearer(key)).status_code == 401


def test_users_cannot_revoke_or_see_each_others_keys_but_admins_can(admin_client, analyst_client, bare):
    _, admins_key = _key(admin_client)
    assert analyst_client.post(f"/api/v1/api-keys/{admins_key['api_key_id']}/revoke").status_code == 404
    assert analyst_client.get("/api/v1/api-keys", params={"all": "true"}).status_code == 403

    analysts_secret, analysts_key = _key(analyst_client)
    everyone = admin_client.get("/api/v1/api-keys", params={"all": "true"}).json()
    assert any(k["api_key_id"] == analysts_key["api_key_id"] for k in everyone)
    r = admin_client.post(f"/api/v1/api-keys/{analysts_key['api_key_id']}/revoke")
    assert r.status_code == 200 and r.json()["revoked_reason"] == "revoked by admin"
    assert bare.get("/api/v1/terms", headers=_bearer(analysts_secret)).status_code == 401


def test_deactivation_and_admin_password_reset_revoke_keys(admin_client, bare):
    for action in ("deactivate", "reset"):
        email = make_user("analyst")
        owner = signed_in_client(email)
        key, _ = _key(owner)
        assert bare.get("/api/v1/terms", headers=_bearer(key)).status_code == 200
        user_id = next(u["user_id"] for u in admin_client.get("/api/v1/users").json() if u["email"] == email)
        if action == "deactivate":
            r = admin_client.patch(f"/api/v1/users/{user_id}", json={"is_active": False})
            assert r.status_code == 200
            admin_client.patch(f"/api/v1/users/{user_id}", json={"is_active": True})   # reactivating doesn't revive it
        else:
            r = admin_client.post(f"/api/v1/users/{user_id}/reset-password",
                                  json={"password": "a new temporary passphrase"})
            assert r.status_code == 200
        assert bare.get("/api/v1/terms", headers=_bearer(key)).status_code == 401, action


def test_invalid_requests_are_rejected(analyst_client):
    for body in [{"name": "", "scope": "read"}, {"name": "x", "scope": "admin"}, {"name": "x", "expires_in_days": 0},
                 {"name": "x", "expires_in_days": 400}]:
        assert analyst_client.post("/api/v1/api-keys", json=body).status_code == 422, body


def test_key_activity_is_audited(admin_client):
    key, row = _key(admin_client, name="audited key")
    admin_client.post(f"/api/v1/api-keys/{row['api_key_id']}/revoke")
    entries = admin_client.get("/api/v1/audit", params={"limit": 50}).json()
    actions = {(e["action"], e["detail"].get("prefix")) for e in entries}
    assert ("api_key.created", row["prefix"]) in actions and ("api_key.revoked", row["prefix"]) in actions
