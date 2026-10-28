from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Connection, Engine, create_engine

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    return create_engine(
        settings.sqlalchemy_url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_pre_ping=True,   # survive database restarts without 500s
        pool_recycle=1800,
    )


def get_connection() -> Iterator[Connection]:
    """FastAPI dependency: one pooled connection per request, read-only by convention.

    The implicit transaction is rolled back on close; endpoints that write commit explicitly.
    """
    with get_engine().connect() as conn:
        yield conn
