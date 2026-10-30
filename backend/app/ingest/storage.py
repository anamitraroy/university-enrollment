"""The landing zone: Azure Blob Storage for the files and an Azure Storage Queue for blob-created events.

Locally both are Microsoft's Azurite emulator; in Azure the same code talks to a storage account,
authenticated by a connection string or by Microsoft Entra ID (DefaultAzureCredential, i.e. a managed
identity when running in Azure). Event Grid delivers `Microsoft.Storage.BlobCreated` events to the queue
in Azure; Azurite has no Event Grid, so the upload API sends the same event itself (INGEST_SEND_EVENTS).

`LandingStore` is the narrow interface the ingest service needs; `MemoryLandingStore` implements it
in memory for tests.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import itertools
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any, Protocol

from app.core.config import Settings

INCOMING = "incoming/"
PROCESSED = "processed/"
FAILED = "failed/"
BLOB_CREATED = "Microsoft.Storage.BlobCreated"
EXTENSIONS = (".xlsx", ".csv")
CONTENT_TYPES = {".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".csv": "text/csv"}


@dataclass(frozen=True)
class BlobInfo:
    name: str
    etag: str
    size: int
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class QueuedEvent:
    message_id: str
    pop_receipt: str
    dequeue_count: int
    content: str


class LandingStore(Protocol):
    container: str

    def ensure(self) -> None: ...
    def upload(self, name: str, data: bytes, metadata: dict[str, str]) -> BlobInfo: ...
    def upload_file(self, name: str, path: Path, metadata: dict[str, str]) -> BlobInfo: ...
    def properties(self, name: str) -> BlobInfo | None: ...
    def download_to(self, name: str, path: Path) -> None: ...
    def list_blobs(self, prefix: str) -> list[BlobInfo]: ...
    def delete(self, name: str) -> None: ...
    def blob_url(self, name: str) -> str: ...
    def send_event(self, content: str) -> None: ...
    def receive_events(self, max_messages: int, visibility_timeout_s: int) -> list[QueuedEvent]: ...
    def delete_event(self, event: QueuedEvent) -> None: ...
    def release(self, event: QueuedEvent, visible_in_s: int) -> None: ...


def data_type_of(blob: BlobInfo) -> str | None:
    """What a file holds. The upload API records it in the blob's metadata; files written by other tools
    say it with their folder: incoming/<type>/<name>.csv|.xlsx (e.g. incoming/enrollments/2027-01.csv).
    A workbook directly in incoming/ is a full workbook. None: a CSV outside a type folder, or an unknown
    folder."""
    from app.etl.sources import WORKBOOK, resolve_data_type

    declared = blob.metadata.get("data_type")
    if declared:
        return resolve_data_type(declared)
    parts = blob.name[len(INCOMING):].split("/") if blob.name.startswith(INCOMING) else []
    if len(parts) > 1:
        return resolve_data_type(parts[0])
    return WORKBOOK if blob.name.lower().endswith(".xlsx") else None


# ---------------------------------------------------------------- events (pure)

def blob_created_event(store: LandingStore, blob: BlobInfo) -> str:
    """A BlobCreated event in Event Grid's schema, Base64-encoded like the queue messages Event Grid writes."""
    event = {
        "id": str(uuid.uuid4()),
        "topic": "local/azurite",
        "subject": f"/blobServices/default/containers/{store.container}/blobs/{blob.name}",
        "eventType": BLOB_CREATED,
        "eventTime": datetime.now(UTC).isoformat(),
        "dataVersion": "",
        "metadataVersion": "1",
        "data": {"api": "PutBlob", "eTag": blob.etag, "contentLength": blob.size, "blobType": "BlockBlob",
                 "url": store.blob_url(blob.name),
                 "contentType": CONTENT_TYPES.get(PurePosixPath(blob.name).suffix.lower(), "application/octet-stream")},
    }
    return base64.b64encode(json.dumps(event).encode()).decode()


def parse_events(content: str) -> list[dict[str, Any]]:
    """Queue message → events. Accepts Base64 or plain JSON, one event or a list, Event Grid or CloudEvents schema."""
    text = content.strip()
    try:
        decoded = base64.b64decode(text, validate=True).decode()
        if decoded.lstrip()[:1] in ("{", "["):
            text = decoded
    except (binascii.Error, UnicodeDecodeError, ValueError):
        pass
    try:
        body = json.loads(text)
    except json.JSONDecodeError:
        return []
    events = body if isinstance(body, list) else [body]
    return [e for e in events if isinstance(e, dict)]


def blob_from_event(event: dict[str, Any], container: str) -> tuple[str, str | None] | None:
    """(blob name, ETag) for a BlobCreated event about an .xlsx or .csv under our container's incoming/, else None."""
    if (event.get("eventType") or event.get("type")) != BLOB_CREATED:
        return None
    marker = f"/containers/{container}/blobs/"
    subject = str(event.get("subject") or "")
    if marker not in subject:
        return None
    name = subject.split(marker, 1)[1]
    if not name.startswith(INCOMING) or not name.lower().endswith(EXTENSIONS):
        return None
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    etag = data.get("eTag") if isinstance(data, dict) else None
    return name, (str(etag) if etag else None)


# ---------------------------------------------------------------- Azure (Azurite locally)

class AzureLandingStore:
    def __init__(self, settings: Settings):
        from azure.storage.blob import BlobServiceClient
        from azure.storage.queue import QueueClient

        self.container = settings.landing_container
        cs = settings.azure_storage_connection_string
        if cs:
            blobs = BlobServiceClient.from_connection_string(cs)
            self._queue = QueueClient.from_connection_string(cs, settings.landing_queue)
        else:
            from azure.identity import DefaultAzureCredential

            credential = DefaultAzureCredential()
            blobs = BlobServiceClient(settings.azure_storage_blob_url, credential=credential)
            self._queue = QueueClient(settings.azure_storage_queue_url, settings.landing_queue, credential=credential)
        self._container = blobs.get_container_client(self.container)

    def ensure(self) -> None:
        from azure.core.exceptions import ResourceExistsError

        with contextlib.suppress(ResourceExistsError):
            self._container.create_container()
        with contextlib.suppress(ResourceExistsError):
            self._queue.create_queue()

    @staticmethod
    def _info(name: str, props: Any) -> BlobInfo:
        return BlobInfo(name=name, etag=str(props.etag).strip('"'), size=int(props.size or 0),
                        metadata=dict(props.metadata or {}))

    def upload(self, name: str, data: bytes, metadata: dict[str, str]) -> BlobInfo:
        self._container.upload_blob(name, data, overwrite=False, metadata=metadata)
        info = self.properties(name)
        assert info is not None
        return info

    def upload_file(self, name: str, path: Path, metadata: dict[str, str]) -> BlobInfo:
        with path.open("rb") as fh:
            self._container.upload_blob(name, fh, overwrite=True, metadata=metadata)
        info = self.properties(name)
        assert info is not None
        return info

    def properties(self, name: str) -> BlobInfo | None:
        from azure.core.exceptions import ResourceNotFoundError

        try:
            return self._info(name, self._container.get_blob_client(name).get_blob_properties())
        except ResourceNotFoundError:
            return None

    def download_to(self, name: str, path: Path) -> None:
        with path.open("wb") as fh:
            self._container.get_blob_client(name).download_blob().readinto(fh)

    def list_blobs(self, prefix: str) -> list[BlobInfo]:
        blobs = self._container.list_blobs(name_starts_with=prefix, include=["metadata"])
        return [self._info(b.name, b) for b in blobs]

    def delete(self, name: str) -> None:
        from azure.core.exceptions import ResourceNotFoundError

        with contextlib.suppress(ResourceNotFoundError):
            self._container.delete_blob(name)

    def blob_url(self, name: str) -> str:
        return str(self._container.get_blob_client(name).url)

    def send_event(self, content: str) -> None:
        self._queue.send_message(content)

    def receive_events(self, max_messages: int, visibility_timeout_s: int) -> list[QueuedEvent]:
        messages = self._queue.receive_messages(max_messages=max_messages, visibility_timeout=visibility_timeout_s)
        return [QueuedEvent(m.id, m.pop_receipt or "", int(m.dequeue_count or 0), str(m.content))
                for m in itertools.islice(messages, max_messages)]

    def delete_event(self, event: QueuedEvent) -> None:
        self._queue.delete_message(event.message_id, event.pop_receipt)

    def release(self, event: QueuedEvent, visible_in_s: int) -> None:
        """Make a received message visible again soon, instead of after the full visibility timeout."""
        self._queue.update_message(event.message_id, event.pop_receipt, visibility_timeout=visible_in_s)


# ---------------------------------------------------------------- in memory (tests)

class MemoryLandingStore:
    """Same behavior as the Azure store, held in dictionaries. Messages become visible again until deleted."""

    def __init__(self, container: str = "landing"):
        self.container = container
        self.blobs: dict[str, tuple[bytes, BlobInfo]] = {}
        self.queue: list[QueuedEvent] = []
        self._version = itertools.count(1)

    def ensure(self) -> None:
        pass

    def upload(self, name: str, data: bytes, metadata: dict[str, str]) -> BlobInfo:
        if name in self.blobs:
            raise FileExistsError(name)
        return self._put(name, data, metadata)

    def upload_file(self, name: str, path: Path, metadata: dict[str, str]) -> BlobInfo:
        return self._put(name, path.read_bytes(), metadata)

    def _put(self, name: str, data: bytes, metadata: dict[str, str]) -> BlobInfo:
        info = BlobInfo(name, f"0x{next(self._version):08X}", len(data), dict(metadata))
        self.blobs[name] = (data, info)
        return info

    def properties(self, name: str) -> BlobInfo | None:
        return self.blobs[name][1] if name in self.blobs else None

    def download_to(self, name: str, path: Path) -> None:
        path.write_bytes(self.blobs[name][0])

    def list_blobs(self, prefix: str) -> list[BlobInfo]:
        return [info for n, (_, info) in sorted(self.blobs.items()) if n.startswith(prefix)]

    def delete(self, name: str) -> None:
        self.blobs.pop(name, None)

    def blob_url(self, name: str) -> str:
        return f"memory://{self.container}/{name}"

    def send_event(self, content: str) -> None:
        self.queue.append(QueuedEvent(uuid.uuid4().hex, "r0", 0, content))

    def receive_events(self, max_messages: int, visibility_timeout_s: int) -> list[QueuedEvent]:
        out = []
        for i, e in enumerate(self.queue[:max_messages]):
            self.queue[i] = QueuedEvent(e.message_id, f"r{e.dequeue_count + 1}", e.dequeue_count + 1, e.content)
            out.append(self.queue[i])
        return out

    def delete_event(self, event: QueuedEvent) -> None:
        self.queue = [e for e in self.queue if e.message_id != event.message_id]

    def release(self, event: QueuedEvent, visible_in_s: int) -> None:
        pass   # messages here are visible again on the next receive anyway


def make_store(settings: Settings) -> LandingStore:
    if not settings.storage_configured:
        raise RuntimeError("the landing zone is not configured: set AZURE_STORAGE_CONNECTION_STRING "
                           "(Azurite locally) or AZURE_STORAGE_BLOB_URL and AZURE_STORAGE_QUEUE_URL")
    return AzureLandingStore(settings)
