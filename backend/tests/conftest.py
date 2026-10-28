import os
from pathlib import Path

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def dataset_path() -> Path:
    path = Path(os.environ.get("DATASET_PATH", REPO_ROOT / "data/University_Student_Synthetic_Dataset.xlsx"))
    if not path.is_file():
        pytest.skip(f"dataset not found at {path}")
    return path


@pytest.fixture(scope="session")
def sheets(dataset_path: Path) -> dict[str, pd.DataFrame]:
    from app.etl.extract import read_workbook

    return read_workbook(dataset_path)
