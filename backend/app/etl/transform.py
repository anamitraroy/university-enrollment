"""Table-specific derivations applied after validation and before quality rules."""

import pandas as pd

from app.etl.issues import Issue, from_mask
from app.etl.spec import TERMS

SEASONS = ("Fall", "Spring", "Summer")


def derive_terms(terms: pd.DataFrame) -> tuple[pd.DataFrame, list[Issue]]:
    """Add season (from the term name) and term_seq (chronological order, 1-based).

    Terms whose season cannot be derived are rejected, since forecasting depends on it.
    """
    df = terms.copy()
    df["season"] = df["term_name"].str.split().str[0]
    bad = ~df["season"].isin(SEASONS).fillna(False).astype(bool)
    issues = from_mask(df, bad, entity=TERMS.name, pk=TERMS.pk, rule_code="TERM_SEASON_UNKNOWN",
                       severity="error", action="rejected",
                       message="term_name must start with a season (Fall, Spring, Summer)",
                       detail_cols=("term_name",), row_numbers=True)
    df = df.loc[~bad].copy()
    df["term_seq"] = df["start_date"].rank(method="first").astype("Int64")
    return df, issues


def mark_dataset_source(df: pd.DataFrame) -> pd.DataFrame:
    """Tables that also receive rows from the running system (integration attempts, LMS activity)
    tag workbook rows, so a reload only compares and reports against rows that came from the workbook."""
    out = df.copy()
    out["source"] = "dataset"
    return out
