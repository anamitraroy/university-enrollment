"""API behaviour that needs no database: health, request IDs, error shape, input validation."""

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app.api.auth import CurrentUser, require_user  # noqa: E402
from app.api.repository import tokenize  # noqa: E402
from app.db import get_connection  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture()
def client():
    app = create_app()
    app.dependency_overrides[get_connection] = lambda: None  # never reached by these tests
    app.dependency_overrides[require_user] = lambda: CurrentUser(1, "t@example.edu", "Test", "analyst", False, 1, "x")
    return TestClient(app)


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_request_id_generated_and_echoed(client):
    generated = client.get("/health").headers["X-Request-ID"]
    assert len(generated) == 32
    assert client.get("/health", headers={"X-Request-ID": "abc-123"}).headers["X-Request-ID"] == "abc-123"


def test_malformed_request_id_is_replaced(client):
    rid = client.get("/health", headers={"X-Request-ID": "bad id\nwith newline"}).headers["X-Request-ID"]
    assert rid != "bad id\nwith newline" and len(rid) == 32


def test_unknown_route_uses_error_shape(client):
    r = client.get("/api/v1/nope")
    body = r.json()["error"]
    assert r.status_code == 404
    assert body["code"] == "not_found" and body["request_id"] == r.headers["X-Request-ID"]


def test_validation_error_lists_fields(client):
    r = client.get("/api/v1/search", params={"limit": 0, "type": "student"})
    assert r.status_code == 422
    fields = {d["field"] for d in r.json()["error"]["details"]}
    assert fields == {"limit", "type"}


def test_tokenize_escapes_like_wildcards_and_caps_tokens():
    tokens, patterns = tokenize("  100%_off  a b c d e f ")
    assert tokens == ["100%_off", "a", "b", "c", "d"]
    assert patterns[0] == r"%100\%\_off%"


def test_api_requires_sign_in():
    app = create_app()
    app.dependency_overrides[get_connection] = lambda: None
    r = TestClient(app).get("/api/v1/terms")
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthenticated"


def test_masking_helpers():
    from app.api.privacy import mask_email, mask_name, mask_student_number

    assert mask_name("Taylor", "Kim") == "T. K."
    assert mask_email("taylor.kim1@student.example.edu") == "t•••@student.example.edu"
    assert mask_student_number("STU-100001") == "STU-1•••01"


# ---------------------------------------------------------------- API keys (guards, without a database)

def _key_app(monkeypatch, scope="read"):
    from app.auth import api_keys

    def resolve(conn, key, ip):
        if key != "eik_AbCd2345_" + "k" * 43:
            return None
        return {"api_key_id": 7, "prefix": "eik_AbCd2345", "scope": scope, "user_id": 3, "email": "k@example.edu",
                "full_name": "Key Owner", "role": "analyst", "must_change_password": False}

    monkeypatch.setattr(api_keys, "resolve", resolve)
    app = create_app()
    app.dependency_overrides[get_connection] = lambda: None
    return TestClient(app)


GOOD = {"Authorization": "Bearer eik_AbCd2345_" + "k" * 43}


def test_api_key_identifies_the_caller(monkeypatch):
    from app.api import auth as auth_api

    client = _key_app(monkeypatch)
    seen = {}

    def probe(user: auth_api.User) -> dict:
        seen.update(user=user)
        return {}

    client.app.add_api_route("/api/v1/_probe", probe)
    assert client.get("/api/v1/_probe", headers=GOOD).status_code == 200
    user = seen["user"]
    assert (user.user_id, user.via_api_key, user.api_key_prefix, user.scope) == (3, True, "eik_AbCd2345", "read")
    assert user.session_id is None and user.csrf_token is None


def test_read_only_key_cannot_write(monkeypatch):
    r = _key_app(monkeypatch, "read").post("/api/v1/forecasts", json={}, headers=GOOD)
    assert r.status_code == 403 and r.json()["error"]["code"] == "insufficient_scope"


def test_unknown_or_malformed_keys_are_401(monkeypatch):
    client = _key_app(monkeypatch)
    for header in ("Bearer eik_AbCd2345_" + "x" * 43, "Basic dXNlcjpwYXNz", "Bearer"):
        r = client.get("/api/v1/terms", headers={"Authorization": header})
        assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_api_key", header


def test_session_only_routes_refuse_api_keys(monkeypatch):
    client = _key_app(monkeypatch, "write")
    for method, path in (("get", "/api/v1/api-keys"), ("get", "/api/v1/users"), ("get", "/api/v1/audit"),
                         ("get", "/api/v1/auth/me"), ("post", "/api/v1/auth/logout")):
        r = getattr(client, method)(path, headers=GOOD)
        assert r.status_code == 403 and r.json()["error"]["code"] == "session_required", path


def test_openapi_offers_the_api_key_scheme():
    schemes = create_app().openapi()["components"]["securitySchemes"]
    assert schemes["API key"]["type"] == "http" and schemes["API key"]["scheme"] == "bearer"


def test_key_format_helpers():
    from app.auth.api_keys import generate, prefix_of

    key, prefix = generate()
    assert prefix_of(key) == prefix and len(prefix) == 12 and len(key) == 12 + 1 + 43
    assert prefix_of("eik_short") is None and prefix_of(key + "x") is None and prefix_of(" " + key) is None


def test_access_log_names_the_caller(monkeypatch):
    """The middleware's access-log line carries the user (and key prefix) set by the auth guard."""
    from app.api import middleware, repository

    monkeypatch.setattr(repository, "list_terms", lambda conn: [])
    lines = []
    monkeypatch.setattr(middleware.log, "info", lambda event, **kw: lines.append((event, kw)))
    _key_app(monkeypatch).get("/api/v1/terms", headers=GOOD)
    access = [kw for event, kw in lines if event == "http.request" and kw["path"] == "/api/v1/terms"]
    assert access and access[0]["user_id"] == 3 and access[0]["api_key"] == "eik_AbCd2345"
