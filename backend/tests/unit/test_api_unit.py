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
