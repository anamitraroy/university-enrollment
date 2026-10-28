import pytest

pytest.importorskip("pydantic_settings")
from app.core.config import Settings  # noqa: E402


def test_password_with_special_characters_is_url_encoded():
    s = Settings(_env_file=None, postgres_user="app", postgres_password="p@ss:w/rd#%", postgres_db="enrollment",
                 postgres_host="db", postgres_port=5432)
    assert s.sqlalchemy_url == "postgresql+psycopg://app:p%40ss%3Aw%2Frd%23%25@db:5432/enrollment"
    assert s.psycopg_dsn.startswith("postgresql://app:p%40ss")


def test_explicit_database_url_wins():
    s = Settings(_env_file=None, database_url="postgresql+psycopg://u:p@h:1/d")
    assert s.sqlalchemy_url == "postgresql+psycopg://u:p@h:1/d"
