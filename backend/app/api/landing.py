"""Landing zone: upload a full workbook or one data type (admins), and follow what happens to it (everyone)."""

import re
import uuid
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import PurePosixPath
from typing import Annotated, cast

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile

from app.api.auth import Admin, Db, request_context, require_user
from app.api.schemas import DataType, Features, Ingestion, UploadType
from app.assistant.llm import unavailable_reason
from app.auth.service import audit
from app.core.config import get_settings
from app.core.errors import AppError, NotFoundError
from app.core.logging import get_logger
from app.etl.sources import DATA_TYPES, LABELS, WORKBOOK, formats_for, resolve_data_type
from app.etl.spec import TABLES
from app.ingest import service as ingest
from app.ingest.storage import INCOMING, LandingStore, blob_created_event, make_store

log = get_logger("api.landing")
router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_user)])
XLSX_MAGIC = b"PK\x03\x04"   # an .xlsx file is a zip archive


@lru_cache
def _store() -> LandingStore:
    store = make_store(get_settings())
    store.ensure()   # the container and queue exist even before the ingest service has started
    return store


def safe_blob_name(original: str, now: datetime | None = None, data_type: str = WORKBOOK) -> str:
    """incoming/[<type>/]<UTC time>-<random>-<sanitized name>.<ext>: unique, sortable, ASCII (blob metadata
    must be). A full workbook goes directly in incoming/, one data type in a folder named after it."""
    base = PurePosixPath(original.replace("\\", "/")).name or "upload.xlsx"
    stem, _, ext = base.rpartition(".")
    ext = f".{ext.lower()}" if stem and f".{ext.lower()}" in (".csv", ".xlsx") else ".xlsx"
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem or base).strip("._")[:80] or "upload"
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    folder = "" if data_type == WORKBOOK else f"{data_type}/"
    return f"{INCOMING}{folder}{stamp}-{uuid.uuid4().hex[:8]}-{stem}{ext}"


def upload_types() -> list[UploadType]:
    out = [UploadType(key=cast(DataType, WORKBOOK), label=LABELS[WORKBOOK], formats=[".xlsx"],
                      sheets=[t.sheet for t in TABLES.values()], columns=[], optional_columns=[])]
    for key, spec in TABLES.items():
        out.append(UploadType(key=cast(DataType, key), label=LABELS[key], formats=list(formats_for(key)),
                              sheets=[spec.sheet], columns=[c.name for c in spec.columns if c.required],
                              optional_columns=[c.name for c in spec.columns if not c.required]))
    return out


@router.get("/features", response_model=Features, tags=["operations"],
            summary="Which optional features (landing zone, assistant) this deployment has configured")
def features() -> Features:
    s = get_settings()
    reason = unavailable_reason(s) if s.ai_configured else None
    return Features(landing_zone=s.storage_configured, assistant=s.ai_configured and reason is None,
                    assistant_model=s.llm_model_name or None, assistant_provider=s.llm_provider or None,
                    assistant_status=reason if s.ai_configured else None, max_upload_mb=s.ingest_max_upload_mb)


@router.get("/ingestions/types", response_model=list[UploadType], tags=["landing zone"],
            summary="What can be uploaded: a full workbook, or one data type with its expected columns")
def list_upload_types() -> list[UploadType]:
    return upload_types()


@router.post("/ingestions", response_model=Ingestion, status_code=202, tags=["landing zone"],
             summary="Upload a full workbook, or one data type as CSV or XLSX (admin). Loaded in the background.")
def upload_workbook(request: Request, admin: Admin, conn: Db,
                    file: Annotated[UploadFile, File(description="The file: .xlsx, or .csv for one data type")],
                    data_type: Annotated[str, Form(description=f"One of: {', '.join(DATA_TYPES)}")] = WORKBOOK,
                    ) -> dict:
    settings = get_settings()
    if not settings.storage_configured:
        raise AppError(503, "landing_zone_not_configured", "The landing zone (Azure Storage) is not configured.")
    kind = resolve_data_type(data_type)
    if kind is None:
        raise AppError(422, "unknown_data_type", f"Unknown data type '{data_type}'.",
                       {"allowed": list(DATA_TYPES)})
    original = file.filename or "upload.xlsx"
    ext = PurePosixPath(original).suffix.lower()
    allowed = formats_for(kind)
    if ext not in allowed:
        what = "an Excel workbook (.xlsx)" if kind == WORKBOOK else "a .csv or .xlsx file"
        raise AppError(422, "wrong_format", f"{LABELS[kind]}: upload {what}.", {"allowed": list(allowed)})
    limit = settings.ingest_max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise AppError(413, "file_too_large", f"The file is larger than {settings.ingest_max_upload_mb} MB.")
    if not data.strip():
        raise AppError(422, "empty_file", "The file is empty.")
    if ext == ".xlsx" and not data.startswith(XLSX_MAGIC):
        raise AppError(422, "not_xlsx", "The file is not a valid .xlsx workbook.")
    if ext == ".csv" and b"\x00" in data[:8192]:
        raise AppError(422, "not_csv", "The file is not a text CSV file.")

    name = safe_blob_name(original, data_type=kind)
    display = PurePosixPath(name).name.split("-", 2)[-1]
    try:
        store = _store()
        blob = store.upload(name, data, {"original_name": display, "uploaded_by": str(admin.user_id),
                                         "data_type": kind})
    except Exception as exc:
        log.exception("landing.upload_failed", blob=name)
        raise AppError(503, "storage_unavailable", "The landing zone could not store the file. Try again.") from exc
    row = ingest.record(conn, blob.name, blob.etag, blob.size, "upload", display, admin.user_id, data_type=kind)
    if settings.ingest_send_events:
        try:
            store.send_event(blob_created_event(store, blob))
        except Exception:
            # Not fatal: the ingest service's scan picks the file up within INGEST_SCAN_INTERVAL_S.
            log.exception("landing.event_failed", blob=blob.name)
    audit(conn, "ingestion.uploaded", request_context(request, admin),
          {"ingestion_id": row["ingestion_id"], "blob": blob.name, "bytes": blob.size, "original_name": original,
           "data_type": kind})
    conn.commit()
    return row


@router.get("/ingestions", response_model=list[Ingestion], tags=["landing zone"],
            summary="Recent workbooks in the landing zone, newest first")
def list_ingestions(conn: Db, limit: Annotated[int, Query(ge=1, le=200)] = 20) -> list[dict]:
    return ingest.list_recent(conn, limit)


@router.get("/ingestions/{ingestion_id}", response_model=Ingestion, tags=["landing zone"])
def get_ingestion(ingestion_id: int, conn: Db) -> dict:
    row = ingest.get(conn, ingestion_id)
    if row is None:
        raise NotFoundError("ingestion", ingestion_id)
    return row
