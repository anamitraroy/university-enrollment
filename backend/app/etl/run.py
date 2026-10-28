"""ETL entry point.

    python -m app.etl.run --file data/University_Student_Synthetic_Dataset.xlsx [--dry-run]

Exit codes: 0 success, 1 load failed, 2 the source file is unusable.
"""

import argparse
import json
import sys
import time
from pathlib import Path

import structlog

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.etl.extract import SourceFormatError, file_sha256, read_workbook
from app.etl.pipeline import PipelineResult, process

log = get_logger("etl")


def _summary(result: PipelineResult, writes: dict | None = None) -> dict:
    tables = {name: {**s, **(writes or {}).get(name, {})} for name, s in result.stats.items()}
    return {"tables": tables, "issues": result.issue_counts()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load the university dataset into Postgres.")
    parser.add_argument("--file", type=Path, required=True, help="path to the .xlsx workbook")
    parser.add_argument("--dry-run", action="store_true", help="validate and report; do not touch the database")
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    started = time.perf_counter()

    try:
        sha = file_sha256(args.file) if args.file.is_file() else ""
        structlog.contextvars.bind_contextvars(source_file=args.file.name, file_sha256=sha[:12])
        log.info("etl.started", dry_run=args.dry_run)
        sheets = read_workbook(args.file)
    except SourceFormatError as exc:
        log.error("etl.source_invalid", error=str(exc))
        return 2

    result = process(sheets)
    log.info("etl.validated", rejected_rows=result.rejected_rows, issues=len(result.issues))

    if args.dry_run:
        print(json.dumps(_summary(result), indent=2))
        log.info("etl.finished", dry_run=True, duration_s=round(time.perf_counter() - started, 2))
        return 0

    import psycopg  # imported here so --dry-run and unit tests need no database driver

    from app.etl.load import Loader

    with psycopg.connect(settings.psycopg_dsn) as conn:
        loader = Loader(conn)
        batch_id = loader.start_batch(args.file.name, sha)
        structlog.contextvars.bind_contextvars(load_batch_id=batch_id)
        try:
            writes = loader.load(batch_id, sheets, result.frames, result.issues)
        except Exception as exc:
            log.exception("etl.load_failed")
            loader.finish_batch(batch_id, "failed", _summary(result), error=f"{type(exc).__name__}: {exc}")
            return 1
        summary = _summary(result, writes)
        loader.finish_batch(batch_id, "succeeded", summary)

    log.info("etl.finished", duration_s=round(time.perf_counter() - started, 2), **{
        "inserted": sum(w["inserted"] for w in writes.values()),
        "updated": sum(w["updated"] for w in writes.values()),
        "rejected_rows": result.rejected_rows,
    })
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
