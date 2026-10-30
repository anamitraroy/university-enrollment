"""ETL entry point.

    python -m app.etl.run --file data/University_Student_Synthetic_Dataset.xlsx [--dry-run]
    python -m app.etl.run --file new_enrollments.csv --type enrollment [--dry-run]

Exit codes: 0 success, 1 load failed, 2 the source file is unusable.
"""

import argparse
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import structlog

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.etl.extract import SourceFormatError, file_sha256
from app.etl.pipeline import PipelineResult, process
from app.etl.sources import DATA_TYPES, WORKBOOK, read_source, resolve_data_type

log = get_logger("etl")


def _summary(result: PipelineResult, writes: dict | None = None, scope: str = WORKBOOK) -> dict:
    writes = writes or {}
    tables = {name: {**result.stats.get(name, {}), **writes.get(name, {})}
              for name in [*result.stats, *(n for n in writes if n not in result.stats)]}
    return {"scope": scope, "tables": tables, "issues": result.issue_counts()}


@dataclass
class LoadOutcome:
    status: Literal["succeeded", "failed", "invalid"]
    batch_id: int | None
    summary: dict[str, Any]
    error: str | None = None


def load_file(path: Path, source_name: str | None = None, sha: str | None = None,
              data_type: str = WORKBOOK) -> LoadOutcome:
    """Validate and load a full workbook, or one data type (.csv or .xlsx). Used by the CLI below and by
    the landing-zone ingest service.

    'invalid' means the file is unusable (wrong format, sheets or columns) and no batch was started.
    """
    settings = get_settings()
    started = time.perf_counter()
    sha = sha or file_sha256(path)
    name = source_name or path.name
    structlog.contextvars.bind_contextvars(source_file=name, file_sha256=sha[:12], data_type=data_type)
    try:
        sheets = read_source(path, data_type, name)
    except SourceFormatError as exc:
        log.error("etl.source_invalid", error=str(exc))
        return LoadOutcome("invalid", None, {}, str(exc))
    except Exception as exc:  # anything else that makes the file unreadable
        log.error("etl.source_unreadable", error=f"{type(exc).__name__}: {exc}")
        return LoadOutcome("invalid", None, {}, f"not a readable file ({type(exc).__name__})")
    result = process(sheets) if data_type == WORKBOOK else None
    if result:
        log.info("etl.validated", rejected_rows=result.rejected_rows, issues=len(result.issues))

    import psycopg  # imported here so --dry-run and unit tests need no database driver

    from app.etl.load import Loader

    with psycopg.connect(settings.psycopg_dsn) as conn:
        loader = Loader(conn)
        batch_id = loader.start_batch(name, sha, data_type)
        structlog.contextvars.bind_contextvars(load_batch_id=batch_id)
        try:
            if result is not None:
                writes = loader.load(batch_id, sheets, result.frames, result.issues)
            else:   # one data type: validated against the stored data, inside the load's lock
                result, writes = loader.load_partial(batch_id, sheets)
                log.info("etl.validated", rejected_rows=result.rejected_rows, issues=len(result.issues))
        except Exception as exc:
            log.exception("etl.load_failed")
            error = f"{type(exc).__name__}: {exc}"
            partial = _summary(result, scope=data_type) if result else {"scope": data_type}
            loader.finish_batch(batch_id, "failed", partial, error=error)
            return LoadOutcome("failed", batch_id, partial, error)
        summary = _summary(result, writes, data_type)
        loader.finish_batch(batch_id, "succeeded", summary)

    log.info("etl.finished", duration_s=round(time.perf_counter() - started, 2), **{
        "inserted": sum(w["inserted"] for w in writes.values()),
        "updated": sum(w["updated"] for w in writes.values()),
        "rejected_rows": result.rejected_rows,
    })
    return LoadOutcome("succeeded", batch_id, summary)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load the university dataset into Postgres.")
    parser.add_argument("--file", type=Path, required=True, help="the .xlsx workbook, or a .csv/.xlsx of one type")
    def data_type(text: str) -> str:
        key = resolve_data_type(text)
        if key is None:
            raise argparse.ArgumentTypeError(f"unknown data type '{text}'; one of: {', '.join(DATA_TYPES)}")
        return key

    parser.add_argument("--type", default=WORKBOOK, type=data_type,
                        help=f"what the file holds: {', '.join(DATA_TYPES)} (default: the full workbook)")
    parser.add_argument("--dry-run", action="store_true", help="validate and report; do not touch the database")
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    log.info("etl.started", dry_run=args.dry_run)

    if args.dry_run:
        try:
            sheets = read_source(args.file, args.type)
        except SourceFormatError as exc:
            log.error("etl.source_invalid", error=str(exc))
            return 2
        if args.type == WORKBOOK:
            result = process(sheets)
        else:   # one data type is checked against what is stored, read-only
            import psycopg

            from app.etl.load import read_current

            with psycopg.connect(settings.psycopg_dsn) as conn, conn.cursor() as cur:
                result = process(sheets, read_current(cur))
        print(json.dumps(_summary(result, scope=args.type), indent=2))
        return 0

    if not args.file.is_file():
        log.error("etl.source_invalid", error=f"source file not found: {args.file}")
        return 2
    outcome = load_file(args.file, data_type=args.type)
    if outcome.status == "invalid":
        return 2
    if outcome.status == "failed":
        return 1
    print(json.dumps(outcome.summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
