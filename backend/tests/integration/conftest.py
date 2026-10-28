"""Signed-in API clients for database tests: one admin, one analyst, created fresh per test session."""

import uuid

import pytest

PASSWORD = "integration-test-passphrase"


def _reachable() -> bool:
    try:
        import psycopg

        from app.core.config import get_settings

        psycopg.connect(get_settings().psycopg_dsn, connect_timeout=3).close()
        return True
    except Exception:
        return False


def make_user(role: str, must_change: bool = False) -> str:
    from app.auth.service import Context, create_user
    from app.db import get_engine

    email = f"test-{role}-{uuid.uuid4().hex[:8]}@example.edu"
    with get_engine().connect() as conn:
        create_user(conn, email, f"Test {role.title()}", role, PASSWORD, Context(email="pytest"),
                    must_change_password=must_change)
    return email


def signed_in_client(email: str):
    from fastapi.testclient import TestClient

    from app.main import create_app

    client = TestClient(create_app())
    r = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    client.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return client


@pytest.fixture(scope="session")
def db_available():
    pytest.importorskip("fastapi")
    pytest.importorskip("psycopg")
    if not _reachable():
        pytest.skip("database not reachable")


@pytest.fixture(scope="session")
def admin_client(db_available):
    return signed_in_client(make_user("admin"))


@pytest.fixture(scope="session")
def analyst_client(db_available):
    return signed_in_client(make_user("analyst"))


@pytest.fixture(scope="session", autouse=True)
def _remove_test_users():
    """Test accounts are deleted afterwards so they don't clutter the Users page."""
    yield
    if not _reachable():
        return
    from sqlalchemy import text

    from app.db import get_engine

    with get_engine().connect() as conn:
        conn.execute(text("DELETE FROM auth.users WHERE email LIKE 'test-%@example.edu' "
                          "OR email LIKE 'lifecycle-%@example.edu'"))
        conn.commit()
