"""Landing-zone ingestion against the compose database, with an in-memory store instead of Azurite.

The ingest service running in the stack watches Azurite, not this store, so the two don't meet.
Rows created here have `pytest-` in their blob and source file names and are removed afterwards.
"""

import io
import uuid
from pathlib import Path

import pytest

pytestmark = pytest.mark.db
psycopg = pytest.importorskip("psycopg")
WORKBOOK = Path(__file__).resolve().parents[2].parent / "data" / "University_Student_Synthetic_Dataset.xlsx"


@pytest.fixture()
def engine(db_available):
    from sqlalchemy import text

    from app.db import get_engine

    def clean():
        with eng.connect() as conn:
            conn.execute(text("DELETE FROM etl.ingestions WHERE blob_name LIKE 'incoming/%pytest-%'"))
            conn.execute(text("DELETE FROM etl.load_batch WHERE source_file LIKE 'pytest-%'"))
            conn.commit()

    eng = get_engine()
    clean()          # also before: files load in order, so a row left waiting by an interrupted run would block
    yield eng
    clean()


@pytest.fixture()
def store():
    from app.ingest.storage import MemoryLandingStore

    return MemoryLandingStore()


def _settings():
    from app.core.config import Settings

    # No LLM: compose sets LLM_* in the test container, and the tests mustn't call a running Ollama for summaries.
    return Settings(ingest_run_forecast=False, ingest_max_attempts=3, llm_provider="")


def _stub_loader(engine):
    """Records a successful batch without touching core data (the real loader is used where it's safe)."""
    from sqlalchemy import text

    from app.etl.run import LoadOutcome

    def load(path, source_name=None, sha=None, data_type="workbook"):
        with engine.connect() as conn:
            bid = conn.execute(text("INSERT INTO etl.load_batch (source_file, file_sha256, status, finished_at, scope) "
                                    "VALUES (:f, :s, 'succeeded', now(), :t) RETURNING load_batch_id"),
                               {"f": f"pytest-{source_name}", "s": sha, "t": data_type}).scalar_one()
            conn.commit()
        load.calls.append((source_name, data_type))
        return LoadOutcome("succeeded", int(bid), {"tables": {data_type: {"inserted": 1, "updated": 0}}})
    load.calls = []
    return load


def _drop(store, data: bytes, label: str, folder: str = "", ext: str = ".xlsx"):
    from app.ingest.storage import blob_created_event

    blob = store.upload(f"incoming/{folder}pytest-{uuid.uuid4().hex[:8]}-{label}{ext}", data,
                        {"original_name": f"pytest-{label}{ext}"})
    store.send_event(blob_created_event(store, blob))
    return blob


def _row(engine, blob):
    from app.ingest.service import get_by_blob

    with engine.connect() as conn:
        return get_by_blob(conn, blob.name, blob.etag)


def test_the_already_loaded_workbook_is_recognized_and_not_loaded_again(engine, store):
    if not WORKBOOK.exists():
        pytest.skip("the workbook is not mounted at /data")
    from sqlalchemy import text

    from app.etl.extract import file_sha256
    from app.ingest.service import drain_queue

    with engine.connect() as conn:
        latest = conn.execute(text("SELECT file_sha256, scope FROM etl.load_batch WHERE status = 'succeeded' "
                                   "ORDER BY finished_at DESC LIMIT 1")).first()
    if latest is None or tuple(latest) != (file_sha256(WORKBOOK), "workbook"):
        pytest.skip("the latest load isn't the bundled workbook (another file was loaded since)")
    blob = _drop(store, WORKBOOK.read_bytes(), "same-as-initial")
    assert drain_queue(engine, store, _settings()) == 1            # the real loader, which is never reached
    row = _row(engine, blob)
    assert row["status"] == "duplicate" and row["load_batch_id"] is not None and "identical" in row["error"]
    assert [n for n in store.blobs if n.startswith("processed/")] and not store.list_blobs("incoming/")


def test_reuploading_an_earlier_version_loads_it_again(engine, store):
    """Identical to the latest load: skipped. Identical to an older one, with another load since: loaded,
    because loading it is what brings that version back."""
    from app.ingest.service import drain_queue

    loader, a, b = _stub_loader(engine), b"PK\x03\x04" + uuid.uuid4().bytes, b"PK\x03\x04" + uuid.uuid4().bytes
    statuses = []
    for label, data in (("v1", a), ("v1-again", a), ("v2", b), ("v1-restore", a)):
        blob = _drop(store, data, label)
        drain_queue(engine, store, _settings(), loader)
        statuses.append(_row(engine, blob)["status"])
    assert statuses == ["succeeded", "duplicate", "succeeded", "succeeded"]
    assert [c[0] for c in loader.calls] == ["pytest-v1.xlsx", "pytest-v2.xlsx", "pytest-v1-restore.xlsx"]


def test_files_load_in_the_order_they_were_received(engine, store):
    from app.ingest.service import drain_queue, process_blob, record

    loader = _stub_loader(engine)
    older = store.upload(f"incoming/pytest-{uuid.uuid4().hex[:8]}-older.xlsx", b"PK\x03\x04" + uuid.uuid4().bytes,
                         {"original_name": "pytest-older.xlsx"})
    with engine.connect() as conn:                                     # received (e.g. uploaded) first
        record(conn, older.name, older.etag, older.size, "upload", "pytest-older.xlsx")
    newer = _drop(store, b"PK\x03\x04" + uuid.uuid4().bytes, "newer")

    assert drain_queue(engine, store, _settings(), loader) == 0        # newer waits: the older one goes first
    assert _row(engine, newer)["status"] == "queued" and len(store.queue) == 1 and loader.calls == []
    process_blob(engine, store, older.name, "event", _settings(), loader)
    assert drain_queue(engine, store, _settings(), loader) == 1
    assert [c[0] for c in loader.calls] == ["pytest-older.xlsx", "pytest-newer.xlsx"]
    assert _row(engine, older)["load_batch_id"] < _row(engine, newer)["load_batch_id"]


def test_a_waiting_file_whose_blob_vanished_is_failed_by_the_scan(engine, store):
    from sqlalchemy import text

    from app.ingest.service import record, scan

    with engine.connect() as conn:            # its event was lost too: only the scan can notice
        record(conn, f"incoming/pytest-{uuid.uuid4().hex[:8]}-vanished.xlsx", "0x1", 10, "upload")
        conn.execute(text("UPDATE etl.ingestions SET received_at = received_at - interval '2 minutes' "
                          "WHERE blob_name LIKE 'incoming/pytest-%-vanished.xlsx'"))
        conn.commit()
    scan(engine, store, _settings())
    with engine.connect() as conn:
        status = conn.execute(text("SELECT status FROM etl.ingestions WHERE blob_name LIKE "
                                   "'incoming/pytest-%-vanished.xlsx'")).scalar_one()
    assert status == "failed"


def test_a_file_removed_before_loading_does_not_hold_others_back(engine, store):
    from app.ingest.service import drain_queue

    gone = _drop(store, b"PK\x03\x04" + uuid.uuid4().bytes, "gone")
    with engine.connect() as conn:
        from app.ingest.service import record
        record(conn, gone.name, gone.etag, gone.size, "upload", "pytest-gone.xlsx")
    store.delete(gone.name)
    drain_queue(engine, store, _settings(), _stub_loader(engine))
    row = _row(engine, gone)
    assert row["status"] == "failed" and "removed" in row["error"] and store.queue == []


def test_a_csv_says_what_it_holds_with_its_folder(engine, store):
    from app.ingest.service import drain_queue

    loader = _stub_loader(engine)
    typed = _drop(store, b"enrollment_id\n1\n", "spring", folder="enrollments/", ext=".csv")
    untyped = _drop(store, b"enrollment_id\n1\n", "loose", ext=".csv")
    drain_queue(engine, store, _settings(), loader)
    assert (_row(engine, typed)["status"], _row(engine, typed)["data_type"]) == ("succeeded", "enrollment")
    assert loader.calls == [("pytest-spring.csv", "enrollment")]
    row = _row(engine, untyped)
    assert row["status"] == "invalid" and "unknown data type" in row["error"]


def test_one_data_type_loads_and_versions_like_a_workbook(engine, store, tmp_path):
    """A real CSV of enrollments through the real loader: only that table changes, the batch says so,
    and loading the original values again restores them."""
    import csv

    from sqlalchemy import text

    from app.etl.run import load_file
    from app.ingest.service import drain_queue

    cols = ["enrollment_id", "student_id", "section_id", "term_id", "enrollment_status", "enrolled_at",
            "final_grade", "final_score", "enrollment_type"]
    with engine.connect() as conn:
        original = conn.execute(text(f"SELECT {', '.join(cols)} FROM core.enrollments "
                                     "WHERE enrollment_type = 'Regular' ORDER BY enrollment_id LIMIT 2")).all()
        sections_before = conn.execute(text("SELECT md5(string_agg(s::text, ',' ORDER BY section_id)) "
                                            "FROM core.sections s")).scalar_one()

    def as_csv(rows, change=None):
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(cols)
        for row in rows:
            values = ["" if v is None else (v.isoformat() if hasattr(v, "isoformat") else v) for v in row]
            w.writerow(values[:-1] + [change or values[-1]])
        return out.getvalue().encode()

    blob = _drop(store, as_csv(original, change="Audit"), "enr", folder="enrollments/", ext=".csv")
    drain_queue(engine, store, _settings())
    row = _row(engine, blob)
    try:
        assert row["status"] == "succeeded", row["error"]
        with engine.connect() as conn:
            types = conn.execute(text("SELECT enrollment_type FROM core.enrollments WHERE enrollment_id = ANY(:ids)"),
                                 {"ids": [r[0] for r in original]}).scalars().all()
            batch = conn.execute(text("SELECT scope, stats FROM etl.load_batch WHERE load_batch_id = :b"),
                                 {"b": row["load_batch_id"]}).one()
            assert conn.execute(text("SELECT md5(string_agg(s::text, ',' ORDER BY section_id)) FROM core.sections s")
                                ).scalar_one() == sections_before            # other tables untouched
        assert types == ["Audit", "Audit"] and batch.scope == "enrollment"
        assert batch.stats["tables"]["enrollment"]["updated"] == 2 and "missing_from_source" not in \
            batch.stats["tables"]["enrollment"]
    finally:   # the original values, loaded the same way, restore the rows
        restore = tmp_path / "restore.csv"
        restore.write_bytes(as_csv(original))
        assert load_file(restore, source_name="pytest-restore.csv", data_type="enrollment").status == "succeeded"
    with engine.connect() as conn:
        restored = conn.execute(text("SELECT count(*) FROM core.enrollments WHERE enrollment_id = ANY(:ids) "
                                     "AND enrollment_type = 'Regular'"), {"ids": [r[0] for r in original]})
        assert restored.scalar_one() == 2


def test_a_new_file_is_loaded_once_even_if_announced_twice(engine, store):
    from app.ingest.service import drain_queue
    from app.ingest.storage import blob_created_event

    loader = _stub_loader(engine)
    blob = _drop(store, b"PK\x03\x04" + uuid.uuid4().bytes, "new")
    store.send_event(blob_created_event(store, blob))               # Event Grid delivers at least once
    drain_queue(engine, store, _settings(), loader)
    row = _row(engine, blob)
    assert row["status"] == "succeeded" and row["attempts"] == 1 and row["trigger"] == "event"
    assert store.queue == []


def test_an_unreadable_file_is_marked_invalid_and_moved_to_failed(engine, store):
    from app.ingest.service import drain_queue

    blob = _drop(store, b"PK\x03\x04 not really a workbook", "broken")
    drain_queue(engine, store, _settings())                          # the real loader
    row = _row(engine, blob)
    assert row["status"] == "invalid" and "not a readable Excel workbook" in row["error"]
    assert any(n.startswith("failed/") for n in store.blobs)


def test_the_scan_finds_a_file_no_event_announced(engine, store):
    from app.ingest.service import scan

    blob = store.upload(f"incoming/pytest-{uuid.uuid4().hex[:8]}-quiet.xlsx", b"PK\x03\x04" + uuid.uuid4().bytes, {})
    assert scan(engine, store, _settings(), _stub_loader(engine)) == 1
    assert _row(engine, blob)["status"] == "succeeded" and _row(engine, blob)["trigger"] == "scan"


def test_a_failing_load_is_retried_then_given_up(engine, store):
    from app.ingest.service import drain_queue

    def broken(path, source_name=None, sha=None, data_type="workbook"):
        raise RuntimeError("database unavailable")

    blob = _drop(store, b"PK\x03\x04" + uuid.uuid4().bytes, "retry")
    for attempt in (1, 2):
        drain_queue(engine, store, _settings(), broken)
        assert _row(engine, blob)["status"] == "queued" and len(store.queue) == 1, attempt
    drain_queue(engine, store, _settings(), broken)
    row = _row(engine, blob)
    assert row["status"] == "failed" and "given up after 3 attempts" in row["error"] and store.queue == []


def test_upload_api_stores_the_file_and_announces_it(admin_client, analyst_client, monkeypatch, store):
    from app.api import landing

    monkeypatch.setattr(landing, "_store", lambda: store)
    monkeypatch.setattr(landing.get_settings(), "azure_storage_connection_string", "configured-for-test")
    data = b"PK\x03\x04" + uuid.uuid4().bytes
    files = {"file": ("Spring 2027.xlsx", io.BytesIO(data),
                      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}

    assert analyst_client.post("/api/v1/ingestions", files=files).status_code == 403   # admins only
    r = admin_client.post("/api/v1/ingestions", files=files)
    assert r.status_code == 202, r.text
    body = r.json()
    try:
        assert body["status"] == "queued" and body["trigger"] == "upload"
        assert body["original_name"] == "Spring_2027.xlsx"
        [name] = list(store.blobs)
        assert name.startswith("incoming/") and store.blobs[name][0] == data
        assert len(store.queue) == 1                                 # the event Azurite can't send
        listed = analyst_client.get("/api/v1/ingestions").json()
        assert any(i["ingestion_id"] == body["ingestion_id"] for i in listed)
    finally:
        from sqlalchemy import text

        from app.db import get_engine
        with get_engine().connect() as conn:
            conn.execute(text("DELETE FROM etl.ingestions WHERE ingestion_id = :id"), {"id": body["ingestion_id"]})
            conn.commit()


@pytest.mark.parametrize("name,data,data_type,code", [
    ("data.csv", b"a,b", "workbook", "wrong_format"),          # a full workbook must be .xlsx
    ("data.xlsx", b"not a zip", "workbook", "not_xlsx"),
    ("data.txt", b"a,b", "enrollment", "wrong_format"),
    ("data.csv", b"\x00\x01\x02", "enrollment", "not_csv"),
    ("data.csv", b"a,b", "grades", "unknown_data_type"),
    ("data.csv", b"  \n", "enrollment", "empty_file"),
])
def test_upload_rejects_what_it_cannot_load(admin_client, monkeypatch, store, name, data, data_type, code):
    from app.api import landing

    monkeypatch.setattr(landing, "_store", lambda: store)
    monkeypatch.setattr(landing.get_settings(), "azure_storage_connection_string", "configured-for-test")
    r = admin_client.post("/api/v1/ingestions", data={"data_type": data_type},
                          files={"file": (name, io.BytesIO(data), "application/octet-stream")})
    assert r.status_code == 422 and r.json()["error"]["code"] == code and not store.blobs


def test_upload_of_one_data_type(admin_client, analyst_client, monkeypatch, store):
    from app.api import landing

    monkeypatch.setattr(landing, "_store", lambda: store)
    monkeypatch.setattr(landing.get_settings(), "azure_storage_connection_string", "configured-for-test")
    types = {t["key"]: t for t in analyst_client.get("/api/v1/ingestions/types").json()}
    assert types["enrollment"]["formats"] == [".xlsx", ".csv"] and "enrolled_at" in types["enrollment"]["columns"]
    assert types["workbook"]["formats"] == [".xlsx"] and len(types["workbook"]["sheets"]) == 10
    r = admin_client.post("/api/v1/ingestions", data={"data_type": "Enrollments"},
                          files={"file": ("spring.csv", io.BytesIO(b"enrollment_id\n1\n"), "text/csv")})
    assert r.status_code == 202, r.text
    body = r.json()
    try:
        [name] = list(store.blobs)
        assert body["data_type"] == "enrollment" and name.startswith("incoming/enrollment/") and name.endswith(".csv")
        assert store.blobs[name][1].metadata["data_type"] == "enrollment"
    finally:
        from sqlalchemy import text

        from app.db import get_engine
        with get_engine().connect() as conn:
            conn.execute(text("DELETE FROM etl.ingestions WHERE ingestion_id = :id"), {"id": body["ingestion_id"]})
            conn.commit()


def test_upload_size_limit(admin_client, monkeypatch, store):
    from app.api import landing

    monkeypatch.setattr(landing, "_store", lambda: store)
    monkeypatch.setattr(landing.get_settings(), "azure_storage_connection_string", "configured-for-test")
    monkeypatch.setattr(landing.get_settings(), "ingest_max_upload_mb", 1)
    big = b"PK\x03\x04" + b"0" * (1024 * 1024)
    r = admin_client.post("/api/v1/ingestions",
                          files={"file": ("big.xlsx", io.BytesIO(big), "application/octet-stream")})
    assert r.status_code == 413 and not store.blobs


def test_a_file_only_the_scan_knows_about_is_not_retried_forever(engine, store):
    from sqlalchemy import text

    from app.ingest.service import scan

    def broken(path, source_name=None, sha=None, data_type="workbook"):
        raise RuntimeError("database unavailable")

    blob = store.upload(f"incoming/pytest-{uuid.uuid4().hex[:8]}-stuck.xlsx", b"PK\x03\x04" + uuid.uuid4().bytes, {})
    for _ in range(3):
        assert scan(engine, store, _settings(), broken) == 1          # a failure doesn't stop the scan
        with engine.connect() as conn:                               # the next scan treats it as waiting too long
            conn.execute(text("UPDATE etl.ingestions SET received_at = received_at - interval '2 minutes' "
                              "WHERE blob_name = :n"), {"n": blob.name})
            conn.commit()
    row = _row(engine, blob)
    assert row["status"] == "failed" and "given up after 3 attempts" in row["error"]
    assert scan(engine, store, _settings(), broken) == 0
