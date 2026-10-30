import hashlib
from pathlib import Path

import pandas as pd


class SourceFormatError(ValueError):
    """The workbook does not have the sheets/columns the pipeline needs. Nothing is loaded."""


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_workbook(path: Path) -> dict[str, pd.DataFrame]:
    """Every sheet the spec needs, keyed by entity name. Extra sheets/columns are ignored.

    Sheet and column names are matched ignoring case, spaces and underscores (see app.etl.sources).
    """
    from app.etl.sources import WORKBOOK, read_source

    return read_source(path, WORKBOOK)
