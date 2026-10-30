"""Landing-zone events and storage behavior (no Azure, no database)."""

import base64
import json
from datetime import UTC, datetime

import pytest

from app.ingest.storage import MemoryLandingStore, blob_created_event, blob_from_event, parse_events

SUBJECT = "/blobServices/default/containers/landing/blobs/incoming/2026-x.xlsx"


def event(**over):
    e = {"eventType": "Microsoft.Storage.BlobCreated", "subject": SUBJECT, "data": {"eTag": "0x8D"}}
    e.update(over)
    return e


def test_events_parse_from_base64_plain_json_and_lists():
    plain = json.dumps(event())
    assert parse_events(plain) == [event()]
    assert parse_events(base64.b64encode(plain.encode()).decode()) == [event()]
    assert len(parse_events(json.dumps([event(), event()]))) == 2
    assert parse_events("not json") == [] and parse_events(base64.b64encode(b"nope").decode()) == []


def test_only_new_files_in_our_incoming_folder_count():
    assert blob_from_event(event(), "landing") == ("incoming/2026-x.xlsx", "0x8D")
    assert blob_from_event({"type": "Microsoft.Storage.BlobCreated", "subject": SUBJECT}, "landing") == \
        ("incoming/2026-x.xlsx", None)                                                      # CloudEvents schema
    assert blob_from_event(event(eventType="Microsoft.Storage.BlobDeleted"), "landing") is None
    assert blob_from_event(event(), "other-container") is None
    assert blob_from_event(event(subject=SUBJECT.replace("incoming/", "processed/")), "landing") is None
    csv_event = event(subject=SUBJECT.replace(".xlsx", ".csv"))
    assert blob_from_event(csv_event, "landing") == ("incoming/2026-x.csv", "0x8D")
    assert blob_from_event(event(subject=SUBJECT.replace(".xlsx", ".txt")), "landing") is None
    assert blob_from_event(event(subject=SUBJECT.replace("incoming/", "incoming/enrollments/")), "landing") == \
        ("incoming/enrollments/2026-x.xlsx", "0x8D")


def test_what_a_file_holds_comes_from_the_upload_or_its_folder():
    from app.ingest.storage import BlobInfo, data_type_of

    assert data_type_of(BlobInfo("incoming/2026-x.xlsx", "e", 1)) == "workbook"
    assert data_type_of(BlobInfo("incoming/Enrollments/spring.csv", "e", 1)) == "enrollment"
    assert data_type_of(BlobInfo("incoming/course-sections/s.xlsx", "e", 1)) == "section"
    assert data_type_of(BlobInfo("incoming/x.csv", "e", 1)) is None              # a CSV must say what it holds
    assert data_type_of(BlobInfo("incoming/grades/x.csv", "e", 1)) is None       # unknown folder
    assert data_type_of(BlobInfo("incoming/x.csv", "e", 1, {"data_type": "student"})) == "student"


def test_the_event_the_upload_sends_is_the_one_the_service_reads():
    store = MemoryLandingStore()
    blob = store.upload("incoming/a.xlsx", b"PK\x03\x04data", {"original_name": "a.xlsx"})
    store.send_event(blob_created_event(store, blob))
    [message] = store.receive_events(5, 60)
    [parsed] = parse_events(message.content)
    assert blob_from_event(parsed, store.container) == ("incoming/a.xlsx", blob.etag)
    assert parsed["data"]["contentLength"] == len(b"PK\x03\x04data")


def test_memory_store_redelivers_until_deleted_and_counts_deliveries():
    store = MemoryLandingStore()
    store.send_event("x")
    first = store.receive_events(1, 60)[0]
    second = store.receive_events(1, 60)[0]
    assert (first.dequeue_count, second.dequeue_count) == (1, 2)
    store.delete_event(second)
    assert store.receive_events(1, 60) == []


def test_memory_store_refuses_to_overwrite_an_upload():
    store = MemoryLandingStore()
    store.upload("incoming/a.xlsx", b"1", {})
    with pytest.raises(FileExistsError):
        store.upload("incoming/a.xlsx", b"2", {})


def test_upload_names_are_unique_safe_and_sortable():
    pytest.importorskip("fastapi")
    from app.api.landing import safe_blob_name

    at = datetime(2026, 10, 30, 9, 5, 7, tzinfo=UTC)
    name = safe_blob_name("C:\\Users\\me\\Spring 2027 (final) ✓.xlsx", at)
    # unsafe characters become _, and a trailing _ is trimmed
    assert name.startswith("incoming/20261030T090507Z-") and name.endswith("-Spring_2027_final.xlsx")
    assert name.isascii() and "/" not in name.removeprefix("incoming/")
    assert safe_blob_name("../../etc/passwd.xlsx", at).endswith("-passwd.xlsx")
    assert safe_blob_name("x.xlsx", at) != safe_blob_name("x.xlsx", at)
    typed = safe_blob_name("Spring enrollments.CSV", at, "enrollment")
    assert typed.startswith("incoming/enrollment/20261030T090507Z-") and typed.endswith("-Spring_enrollments.csv")
