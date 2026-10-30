"""Landing-zone ingestion: a file arrives in Blob Storage, an event announces it, it is loaded.

    python -m app.ingest.service          # the ingest service (runs until stopped)
    python -m app.ingest.service --once   # process what is waiting, then exit

What a file holds (its data type) comes from the upload (blob metadata) or its folder:
  incoming/<name>.xlsx               a full workbook, all ten sheets
  incoming/<type>/<name>.csv|.xlsx   one data type, e.g. incoming/enrollments/spring-2027.csv

Flow for one file:
  1. A BlobCreated event arrives on the queue (from Event Grid in Azure, or from the upload API locally).
     A periodic scan of incoming/ is the safety net for events that never arrive.
  2. The (blob, ETag) pair gets one row in etl.ingestions; a repeated event for the same version finds
     it and does nothing, so a file version is loaded at most once.
  3. Files load in the order they were received: a file waits while an older one is still waiting or
     loading, so a later version of the same rows always wins.
  4. The file is downloaded and hashed. If the latest successful load was this same file and data type,
     loading it again would change nothing: the ingestion is marked 'duplicate'. (After any other load, the
     same file is loaded again, so re-uploading an earlier version restores it.)
  5. The ETL runs exactly as `make etl` does (same validation, quality rules, one transaction); one data
     type is validated against the stored data inside that transaction.
  6. On success, a new forecast if any row changed, then the plain-language summaries (when the model is available).
  7. The blob moves to processed/ or failed/, and the event is deleted from the queue.

A load that keeps failing (e.g. the database is down) is retried on the next delivery or scan; after
INGEST_MAX_ATTEMPTS attempts the ingestion is marked failed.
"""

from __future__ import annotations

import argparse
import signal
import sys
import tempfile
import threading
import time
from pathlib import Path, PurePosixPath
from typing import Any

from sqlalchemy import Connection, Engine, text

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging, get_logger
from app.ingest.storage import (
    EXTENSIONS,
    FAILED,
    INCOMING,
    PROCESSED,
    LandingStore,
    blob_from_event,
    data_type_of,
    make_store,
    parse_events,
)

log = get_logger("ingest")

STALE_LOADING = "30 minutes"     # a 'loading' row older than this belongs to a worker that died
VISIBILITY_TIMEOUT_S = 600       # an event being worked on stays hidden from other consumers this long
TERMINAL = ("succeeded", "failed", "invalid", "duplicate")
DEFER_S = 15                     # a file waiting for an older one is offered again after this long
DELIVERIES_PER_ATTEMPT = 10      # queue deliveries allowed per load attempt before a message is dropped

INGESTION_COLS = """i.ingestion_id, i.blob_name, i.etag, i.size_bytes, i.data_type, i.status, i.trigger,
                    i.original_name, i.uploaded_by, u.email AS uploaded_by_email, i.load_batch_id,
                    i.forecast_run_id, i.attempts, i.error, i.received_at, i.started_at, i.finished_at"""


# ---------------------------------------------------------------- bookkeeping

def record(conn: Connection, blob_name: str, etag: str, size: int | None, trigger: str,
           original_name: str | None = None, uploaded_by: int | None = None,
           data_type: str = "workbook") -> dict[str, Any]:
    """The ingestion row for this file version, created if new. Idempotent per (blob, ETag)."""
    conn.execute(text("""
        INSERT INTO etl.ingestions (blob_name, etag, size_bytes, trigger, original_name, uploaded_by, data_type)
        VALUES (:name, :etag, :size, :trigger, :orig, :by, :type)
        ON CONFLICT (blob_name, etag) DO NOTHING"""),
        {"name": blob_name, "etag": etag, "size": size, "trigger": trigger, "orig": original_name, "by": uploaded_by,
         "type": data_type})
    conn.commit()
    return get_by_blob(conn, blob_name, etag)


def get_by_blob(conn: Connection, blob_name: str, etag: str) -> dict[str, Any]:
    row = conn.execute(text(f"""SELECT {INGESTION_COLS} FROM etl.ingestions i
                                LEFT JOIN auth.users u ON u.user_id = i.uploaded_by
                                WHERE i.blob_name = :n AND i.etag = :e"""),
                       {"n": blob_name, "e": etag}).mappings().one()
    return dict(row)


def get(conn: Connection, ingestion_id: int) -> dict[str, Any] | None:
    row = conn.execute(text(f"""SELECT {INGESTION_COLS} FROM etl.ingestions i
                                LEFT JOIN auth.users u ON u.user_id = i.uploaded_by
                                WHERE i.ingestion_id = :id"""), {"id": ingestion_id}).mappings().first()
    return dict(row) if row else None


def list_recent(conn: Connection, limit: int) -> list[dict[str, Any]]:
    rows = conn.execute(text(f"""SELECT {INGESTION_COLS} FROM etl.ingestions i
                                 LEFT JOIN auth.users u ON u.user_id = i.uploaded_by
                                 ORDER BY i.received_at DESC, i.ingestion_id DESC LIMIT :n"""),
                        {"n": limit}).mappings().all()
    return [dict(r) for r in rows]


class Deferred(Exception):
    """An older file is still waiting or loading; this one goes after it, so loads keep the order received."""


def _claim(conn: Connection, ingestion_id: int) -> str:
    """queued (or a stale 'loading' left by a dead worker) -> loading, if no older file is still pending.

    Returns 'claimed', 'waiting' (an older file goes first) or 'busy' (someone else has it, or it's done).
    Files are loaded strictly in the order they were received: a later upload of the same rows must win,
    whichever worker or event gets to it first.
    """
    claimable = (f"(me.status = 'queued' OR (me.status = 'loading' "
                 f"AND me.started_at < now() - interval '{STALE_LOADING}'))")
    older_pending = """EXISTS (SELECT 1 FROM etl.ingestions o
                               WHERE o.status IN ('queued', 'loading')
                                 AND (o.received_at, o.ingestion_id) < (me.received_at, me.ingestion_id))"""
    claimed = conn.execute(text(f"""
        UPDATE etl.ingestions me SET status = 'loading', attempts = attempts + 1, started_at = now(), error = NULL
        WHERE me.ingestion_id = :id AND {claimable} AND NOT {older_pending}
        RETURNING me.ingestion_id"""), {"id": ingestion_id}).first()
    if claimed is not None:
        conn.commit()
        return "claimed"
    waiting = conn.execute(text(f"SELECT {claimable} AND {older_pending} FROM etl.ingestions me "
                                "WHERE me.ingestion_id = :id"), {"id": ingestion_id}).scalar()
    conn.commit()
    return "waiting" if waiting else "busy"


def _finish(conn: Connection, ingestion_id: int, status: str, *, batch_id: int | None = None,
            run_id: int | None = None, sha: str | None = None, error: str | None = None) -> None:
    conn.execute(text("""
        UPDATE etl.ingestions SET status = :status, load_batch_id = COALESCE(:batch, load_batch_id),
               forecast_run_id = COALESCE(:run, forecast_run_id), file_sha256 = COALESCE(:sha, file_sha256),
               error = :error, finished_at = now()
        WHERE ingestion_id = :id"""),
        {"status": status, "batch": batch_id, "run": run_id, "sha": sha, "error": error, "id": ingestion_id})
    conn.commit()


def _unchanged_since(conn: Connection, sha: str, data_type: str) -> int | None:
    """The latest successful load, if it was this same file as this same data type: loading it again would
    change nothing. Any other load since (even of other data) means it must be loaded again, so that
    re-uploading an earlier version restores that version."""
    row = conn.execute(text("SELECT load_batch_id, file_sha256, scope FROM etl.load_batch WHERE status = 'succeeded' "
                            "ORDER BY finished_at DESC LIMIT 1")).first()
    return int(row[0]) if row and row[1] == sha and row[2] == data_type else None


def _rows_written(summary: dict[str, Any]) -> int:
    return sum(int(t.get("inserted", 0)) + int(t.get("updated", 0)) for t in (summary.get("tables") or {}).values())


# ---------------------------------------------------------------- one file

def process_blob(engine: Engine, store: LandingStore, blob_name: str, trigger: str, settings: Settings,
                 loader: Any = None) -> dict[str, Any] | None:
    """Ingest one blob. Returns its ingestion row, or None if the blob no longer exists.

    Raises Deferred when an older file must load first, and re-raises errors that are worth retrying
    (the row is back to 'queued'). `loader` replaces app.etl.run.load_file in tests.
    """
    from app.etl.extract import file_sha256
    from app.etl.run import load_file
    from app.etl.sources import LABELS, WORKBOOK

    load = loader or load_file
    blob = store.properties(blob_name)
    if blob is None:
        log.info("ingest.blob_gone", blob=blob_name)
        with engine.connect() as conn:   # don't leave a row that would hold later files back
            conn.execute(text("UPDATE etl.ingestions SET status = 'failed', finished_at = now(), "
                              "error = 'the file was removed from the landing zone before it was loaded' "
                              "WHERE blob_name = :n AND status IN ('queued', 'loading')"), {"n": blob_name})
            conn.commit()
        return None
    data_type = data_type_of(blob)
    with engine.connect() as conn:
        row = record(conn, blob.name, blob.etag, blob.size, trigger, blob.metadata.get("original_name"),
                     data_type=data_type or WORKBOOK)
        if row["status"] in TERMINAL:
            return row
        claim = _claim(conn, row["ingestion_id"])
        if claim == "waiting":
            raise Deferred(blob.name)
        if claim == "busy":
            return row
        ingestion_id = row["ingestion_id"]

    log.info("ingest.started", ingestion_id=ingestion_id, blob=blob.name, trigger=trigger, size=blob.size,
             data_type=data_type)
    status, batch_id, run_id, sha, error, written = "failed", None, None, None, None, 0
    name = blob.metadata.get("original_name") or PurePosixPath(blob.name).name
    with tempfile.TemporaryDirectory(prefix="ingest-") as tmp:
        path = Path(tmp) / f"upload{PurePosixPath(blob.name).suffix.lower()}"
        try:
            store.download_to(blob.name, path)
            sha = file_sha256(path)
            if data_type is None:
                status = "invalid"
                error = ("unknown data type: put a CSV file in a folder named after its data type, "
                         f"e.g. {INCOMING}enrollments/, or upload it on the Ops page")
            else:
                with engine.connect() as conn:
                    previous = _unchanged_since(conn, sha, data_type)
                if previous is not None:
                    status, batch_id = "duplicate", previous
                    error = (f"identical to the latest load (batch {previous}, {LABELS[data_type].lower()}); "
                             "nothing to load")
                else:
                    outcome = load(path, source_name=name, sha=sha, data_type=data_type)
                    status, batch_id, error = outcome.status, outcome.batch_id, outcome.error
                    written = _rows_written(outcome.summary)
        except Exception as exc:  # the database or storage failed: record it, let the caller decide on retry
            log.exception("ingest.error", ingestion_id=ingestion_id)
            # Back to queued for the next delivery or scan; failed for good after INGEST_MAX_ATTEMPTS tries,
            # so a file only the scan knows about can't be retried forever.
            with engine.connect() as conn:
                gave_up = conn.execute(text("""
                    UPDATE etl.ingestions
                    SET status = CASE WHEN attempts >= :max THEN 'failed' ELSE 'queued' END,
                        finished_at = CASE WHEN attempts >= :max THEN now() END,
                        error = :e || CASE WHEN attempts >= :max THEN ' (given up after ' || attempts || ' attempts)'
                                           ELSE '' END
                    WHERE ingestion_id = :id
                    RETURNING status = 'failed'"""),
                    {"e": f"{type(exc).__name__}: {exc}", "id": ingestion_id,
                     "max": settings.ingest_max_attempts}).scalar()
                conn.commit()
                if not gave_up:
                    raise
                return get(conn, ingestion_id)

        if status == "succeeded":
            # a load that changed nothing needs no new forecast
            run_id = _forecast_and_summaries(engine, batch_id, settings,
                                             forecast=settings.ingest_run_forecast and written > 0)

        archive = (PROCESSED if status in ("succeeded", "duplicate") else FAILED) + \
            f"{ingestion_id}-{PurePosixPath(blob.name).name}"
        try:
            store.upload_file(archive, path, {**blob.metadata, "ingestion_id": str(ingestion_id), "status": status,
                                              "data_type": data_type or "unknown"})
            store.delete(blob.name)
        except Exception:
            log.exception("ingest.archive_failed", ingestion_id=ingestion_id, blob=blob.name)

    with engine.connect() as conn:
        _finish(conn, ingestion_id, status, batch_id=batch_id, run_id=run_id, sha=sha, error=error)
        final = get(conn, ingestion_id)
    log.info("ingest.finished", ingestion_id=ingestion_id, status=status, load_batch_id=batch_id,
             forecast_run_id=run_id, error=error)
    return final


def _forecast_and_summaries(engine: Engine, batch_id: int | None, settings: Settings,
                            forecast: bool = True) -> int | None:
    """After a successful load: a new forecast (if anything changed), then summaries. Best effort: the load
    already succeeded."""
    from app.forecast.service import run_forecast

    run_id: int | None = None
    with engine.connect() as conn:
        if forecast:
            try:
                run_id = run_forecast(conn, created_by="landing-zone ingest")
            except Exception:
                log.exception("ingest.forecast_failed", load_batch_id=batch_id)
        from app.assistant.llm import unavailable_reason

        if settings.ai_configured and unavailable_reason(settings) is None:   # e.g. Ollama not started
            from app.assistant import summaries

            for kind, target in (("load", batch_id), ("forecast", run_id)):
                if target is None:
                    continue
                try:
                    if kind == "load":
                        summaries.summarize_load(conn, target, settings, user_id=None)
                    else:
                        summaries.summarize_forecast(conn, target, settings, user_id=None)
                except Exception:
                    log.exception("ingest.summary_failed", kind=kind, target=target)
    return run_id


# ---------------------------------------------------------------- the service

def handle_event(engine: Engine, store: LandingStore, content: str, settings: Settings,
                 loader: Any = None) -> int:
    """Process every file a queue message announces. Returns how many it named."""
    names = [b for e in parse_events(content) if (b := blob_from_event(e, store.container))]
    for name, _ in names:
        process_blob(engine, store, name, "event", settings, loader)
    return len(names)


def drain_queue(engine: Engine, store: LandingStore, settings: Settings, loader: Any = None,
                batch: int = 4) -> int:
    handled = 0
    for event in store.receive_events(batch, VISIBILITY_TIMEOUT_S):
        try:
            handle_event(engine, store, event.content, settings, loader)
        except Deferred as d:
            log.info("ingest.deferred", blob=str(d), reason="an older file is still waiting")
            store.release(event, DEFER_S)
            continue
        except Exception:
            # Failed loads give up through the row's attempt count; this cap is for errors before a file
            # could even be claimed (storage or database unreachable), so a message can't circulate forever.
            if event.dequeue_count >= settings.ingest_max_attempts * DELIVERIES_PER_ATTEMPT:
                log.error("ingest.event_dropped", message_id=event.message_id, attempts=event.dequeue_count)
                _give_up(engine, store, event.content, event.dequeue_count)
                store.delete_event(event)
            continue  # otherwise the event reappears after the visibility timeout and is retried
        store.delete_event(event)
        handled += 1
    return handled


def _give_up(engine: Engine, store: LandingStore, content: str, attempts: int) -> None:
    with engine.connect() as conn:
        for name, _ in [b for e in parse_events(content) if (b := blob_from_event(e, store.container))]:
            conn.execute(text("""UPDATE etl.ingestions SET status = 'failed', finished_at = now(),
                                 error = COALESCE(error, '') || :note
                                 WHERE blob_name = :n AND status IN ('queued', 'loading')"""),
                         {"n": name, "note": f" (given up after {attempts} attempts)"})
        conn.commit()


def _fail_vanished(engine: Engine, present: set[str]) -> None:
    """A waiting file whose blob was deleted (and whose event was lost) would hold every later file back
    for good, since files load in order: it is marked failed."""
    with engine.connect() as conn:
        waiting = conn.execute(text(f"""
            SELECT ingestion_id, blob_name FROM etl.ingestions
            WHERE (status = 'queued' OR (status = 'loading' AND started_at < now() - interval '{STALE_LOADING}'))
              AND received_at < now() - interval '1 minute'""")).all()
        gone = [int(r[0]) for r in waiting if r[1] not in present]
        if gone:
            conn.execute(text("UPDATE etl.ingestions SET status = 'failed', finished_at = now(), "
                              "error = 'the file was removed from the landing zone before it was loaded' "
                              "WHERE ingestion_id = ANY(:ids)"), {"ids": gone})
            log.warning("ingest.vanished", ingestion_ids=gone)
        conn.commit()


def scan(engine: Engine, store: LandingStore, settings: Settings, loader: Any = None) -> int:
    """Safety net: files in incoming/ that no event announced, whose event was lost, or whose worker died.

    Oldest first (upload names start with the time), so files found this way also load in order."""
    found = 0
    blobs = [b for b in store.list_blobs(INCOMING) if b.name.lower().endswith(EXTENSIONS)]
    _fail_vanished(engine, {b.name for b in blobs})
    for blob in sorted(blobs, key=lambda b: (PurePosixPath(b.name).name, b.name)):
        with engine.connect() as conn:
            row = conn.execute(text(f"""
                SELECT status, received_at < now() - interval '1 minute' AS old,
                       started_at < now() - interval '{STALE_LOADING}' AS stale
                FROM etl.ingestions WHERE blob_name = :n AND etag = :e"""),
                               {"n": blob.name, "e": blob.etag}).mappings().first()
        if (row is None or (row["status"] == "queued" and row["old"])
                or (row["status"] == "loading" and row["stale"])):
            found += 1
            try:
                process_blob(engine, store, blob.name, "scan", settings, loader)
            except Deferred:
                pass      # an older file goes first; this one is picked up after it
            except Exception:
                log.warning("ingest.scan_retry_later", blob=blob.name)   # recorded on the row; next scan retries
    return found


def run(stop: threading.Event, settings: Settings, poll_s: float = 2.0) -> None:
    from app.db import get_engine

    engine, store = get_engine(), make_store(settings)
    store.ensure()
    log.info("ingest.started_service", container=store.container, queue=settings.landing_queue,
             scan_interval_s=settings.ingest_scan_interval_s)
    next_scan = 0.0
    while not stop.is_set():
        try:
            if time.monotonic() >= next_scan:
                scan(engine, store, settings)
                next_scan = time.monotonic() + settings.ingest_scan_interval_s
            if drain_queue(engine, store, settings):
                continue
        except Exception:
            log.exception("ingest.loop_error")  # storage or database briefly unavailable; try again
        stop.wait(poll_s)
    log.info("ingest.stopped")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load workbooks that arrive in the landing zone")
    parser.add_argument("--once", action="store_true", help="process the queue and incoming/ once, then exit")
    args = parser.parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    if not settings.storage_configured:
        log.error("ingest.misconfigured", reason="no Azure Storage connection string or account URLs")
        return 1
    if args.once:
        from app.db import get_engine

        engine, store = get_engine(), make_store(settings)
        store.ensure()
        print({"events": drain_queue(engine, store, settings), "scanned": scan(engine, store, settings)})
        return 0
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    run(stop, settings)
    return 0


if __name__ == "__main__":
    sys.exit(main())
