import hashlib
from pathlib import Path

import pandas as pd

from app.etl.spec import TABLES


class SourceFormatError(ValueError):
    """The workbook does not have the sheets/columns the pipeline needs. Nothing is loaded."""


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_workbook(path: Path) -> dict[str, pd.DataFrame]:
    """Read every sheet the spec needs, keyed by entity name. Extra sheets/columns are ignored."""
    if not path.is_file():
        raise SourceFormatError(f"source file not found: {path}")
    workbook = pd.read_excel(path, sheet_name=None, dtype=object)

    missing_sheets = [s.sheet for s in TABLES.values() if s.sheet not in workbook]
    if missing_sheets:
        raise SourceFormatError(f"missing sheets: {', '.join(missing_sheets)}")

    sheets: dict[str, pd.DataFrame] = {}
    problems = []
    for spec in TABLES.values():
        df = workbook[spec.sheet]
        df.columns = [str(c).strip() for c in df.columns]
        missing_cols = [c for c in spec.source_columns if c not in df.columns]
        if missing_cols:
            problems.append(f"{spec.sheet}: missing columns {', '.join(missing_cols)}")
            continue
        df = df.dropna(how="all")  # trailing blank rows in Excel are not data
        df.index = df.index + 2     # index = Excel row number (row 1 is the header)
        sheets[spec.name] = df
    if problems:
        raise SourceFormatError("; ".join(problems))
    return sheets
