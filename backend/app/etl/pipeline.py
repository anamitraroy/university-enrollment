"""Pure transformation from raw sheets to load-ready frames. No database access."""

from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import pandas as pd

from app.etl.issues import Issue
from app.etl.quality import run_quality_rules
from app.etl.spec import TABLES, TableSpec
from app.etl.transform import derive_terms, mark_dataset_source
from app.etl.validate import coerce_column, validate_table


@dataclass
class PipelineResult:
    frames: dict[str, pd.DataFrame]
    issues: list[Issue]
    stats: dict[str, dict[str, int]] = field(default_factory=dict)

    def issue_counts(self) -> dict[str, dict[str, Any]]:
        """{rule_code: {"action": ..., "count": n}} sorted by count, for logs and summaries."""
        counts = Counter((i.rule_code, i.action) for i in self.issues)
        return {code: {"action": action, "count": n}
                for (code, action), n in sorted(counts.items(), key=lambda kv: -kv[1])}

    @property
    def rejected_rows(self) -> int:
        return sum(s["rejected"] for s in self.stats.values())


def typed_current(rows: list[tuple], spec: TableSpec) -> pd.DataFrame:
    """Rows read from a core table → the same dtypes validation produces, so they combine with new rows."""
    df = pd.DataFrame([[float(v) if isinstance(v, Decimal) else v for v in r] for r in rows],
                      columns=spec.load_columns, dtype=object)
    out = pd.DataFrame(index=df.index)
    for col in spec.columns:
        out[col.name] = coerce_column(df[col.name], col)[0]
    for derived in spec.derived:
        out[derived] = df[derived].astype("Int64") if derived == "term_seq" else df[derived].astype("string")
    return out


def _dataset_rows(df: pd.DataFrame) -> pd.DataFrame:
    """Rules only look at workbook-sourced rows (LMS activity and app-made integration events are excluded)."""
    return df.loc[df["source"] == "dataset"] if "source" in df.columns else df


def process(sheets: dict[str, pd.DataFrame],
            current: dict[str, pd.DataFrame] | None = None) -> PipelineResult:
    """Validate, derive and check. `sheets` holds the raw rows being loaded.

    Full workbook (current is None): every table comes from the file, as before.
    One data type (current = every table as stored now): tables not in `sheets` are taken from the database
    as they are; the uploaded rows are validated against them (parents, unique values) and combined with
    the stored rows of their table, so the quality rules see the data as it will be after the load. The
    frames returned are only what to write: the uploaded rows, all terms if terms changed (their order is
    recomputed), and stored rows a rule corrected.
    """
    partial = current is not None
    current = current or {}
    combined: dict[str, pd.DataFrame] = {}
    issues: list[Issue] = []
    accepted_keys: dict[str, set[int]] = {}
    stats: dict[str, dict[str, int]] = {}
    write_keys: dict[str, set[int]] = {}

    for name, spec in TABLES.items():  # parents first, so FK checks see final parent keys
        stored = current.get(name)
        if name not in sheets:
            if stored is None:
                raise ValueError(f"no rows for {name}: pass every sheet, or the stored tables")
            accepted_keys[name] = set(stored[spec.pk].astype(int))
            combined[name] = _dataset_rows(stored)
            continue
        df, found = validate_table(sheets[name], spec, accepted_keys, existing=stored)
        issues += found
        accepted = len(df)
        if stored is not None:
            stored = _dataset_rows(stored)
        if name == "term":
            if stored is not None:
                keep = stored.loc[~stored[spec.pk].isin(df[spec.pk]), spec.source_columns]
                df = pd.concat([keep, df]).sort_values(spec.pk)
            df, found = derive_terms(df)
            issues += found
            write_keys[name] = set(df[spec.pk].astype(int))   # term order may shift for every term
        else:
            if "source" in spec.derived:
                df = mark_dataset_source(df)
            write_keys[name] = set(df[spec.pk].astype(int))
            if stored is not None:
                df = pd.concat([stored.loc[~stored[spec.pk].isin(df[spec.pk])], df])
        combined[name] = df.reset_index(drop=True) if partial else df
        accepted_keys[name] = set(df[spec.pk].astype(int))
        read = len(sheets[name])
        stats[name] = {"read": read, "accepted": accepted, "rejected": read - accepted}

    combined, found = run_quality_rules(combined)
    issues += found
    if not partial:
        return PipelineResult(frames=combined, issues=issues, stats=stats)

    for i in found:   # a correction to a stored row must be written too, or it would only be reported
        if i.action == "corrected" and i.entity_id is not None:
            write_keys.setdefault(i.entity, set()).add(i.entity_id)
    frames = {name: combined[name].loc[combined[name][TABLES[name].pk].isin(keys)].copy()
              for name, keys in write_keys.items() if keys}
    return PipelineResult(frames=frames, issues=issues, stats=stats)
