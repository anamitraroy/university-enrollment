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
                       detail_cols=("term_name",))
    df = df.loc[~bad].copy()
    df["term_seq"] = df["start_date"].rank(method="first").astype("Int64")
    return df, issues


def derive_integration_events(events: pd.DataFrame) -> pd.DataFrame:
    df = events.copy()
    df["source"] = "dataset"
    return df
