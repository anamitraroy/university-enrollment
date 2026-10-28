"""Forecast CLI: python -m app.forecast.run [--term TERM_ID]

Run by compose after each ETL load so the app always has a current forecast.
"""

import argparse
import sys

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.db import get_engine
from app.forecast.service import run_forecast

log = get_logger("forecast")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Forecast next-term course demand.")
    parser.add_argument("--term", type=int, default=None, help="target term_id (default: next open term)")
    args = parser.parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    try:
        with get_engine().connect() as conn:
            run_id = run_forecast(conn, args.term, created_by="system")
    except Exception:
        log.exception("forecast.cli_failed")
        return 1
    print(f"forecast run {run_id} succeeded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
