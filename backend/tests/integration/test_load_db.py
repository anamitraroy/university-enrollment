"""Loader against a real Postgres (run with `make test-db`). Requires migrations at head."""

import pytest

pytestmark = pytest.mark.db

psycopg = pytest.importorskip("psycopg")


@pytest.fixture()
def conn():
    from app.core.config import get_settings

    try:
        c = psycopg.connect(get_settings().psycopg_dsn, connect_timeout=3)
    except psycopg.OperationalError as exc:
        pytest.skip(f"database not reachable: {exc}")
    yield c
    # A failed test load leaves its batch row behind (the row is committed before loading, as in
    # production). Remove it so the shared database doesn't show a load stuck in "running".
    c.rollback()
    with c.cursor() as cur:
        cur.execute("DELETE FROM etl.load_batch WHERE source_file = 'test.xlsx' AND status <> 'succeeded'")
    c.commit()
    c.close()


def _load(conn, sheets, result):
    from app.etl.load import Loader

    loader = Loader(conn)
    batch = loader.start_batch("test.xlsx", "0" * 64)
    writes = loader.load(batch, sheets, result.frames, result.issues)
    loader.finish_batch(batch, "succeeded", {})
    return writes


def test_second_load_is_a_no_op(conn, sheets):
    from app.etl.pipeline import process

    result = process(sheets)
    _load(conn, sheets, result)
    writes = _load(conn, sheets, result)
    assert sum(w["inserted"] + w["updated"] for w in writes.values()) == 0
    # Every workbook enrollment is stored once. Not "the table has 5,000 rows": uploads of one data type can
    # add enrollments the workbook doesn't have, and a reload reports them, it doesn't delete them.
    ids = [int(i) for i in result.frames["enrollment"]["enrollment_id"]]
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM core.enrollments WHERE enrollment_id = ANY(%s)", (ids,))
        assert cur.fetchone()[0] == len(ids) == 5000


def test_failed_load_rolls_back(conn, sheets):
    from app.etl.load import Loader
    from app.etl.pipeline import process

    result = process(sheets)
    bad = dict(result.frames)
    bad["enrollment"] = bad["enrollment"].copy()
    bad["enrollment"].iloc[0, bad["enrollment"].columns.get_loc("section_id")] = 999_999
    loader = Loader(conn)
    batch = loader.start_batch("test.xlsx", "1" * 64)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        loader.load(batch, sheets, bad, result.issues)
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM raw.source_row WHERE load_batch_id = %s", (batch,))
        assert cur.fetchone()[0] == 0
