"""Hard validation: anything failing here cannot be stored safely and the row is rejected.

Checks per table (driven by spec.TableSpec): type coercion, required values, allowed values,
numeric ranges, primary/unique key duplicates and foreign keys against parent rows that
were themselves accepted. A rejected parent therefore cascades to its children.
"""

from collections.abc import Mapping
from typing import Any

import pandas as pd

from app.etl.issues import Issue, from_mask
from app.etl.spec import Column, TableSpec


def _bool(mask: Any, index: pd.Index) -> pd.Series:
    """Normalize a (possibly nullable) mask to a plain bool Series."""
    return pd.Series(mask, index=index).fillna(False).astype(bool)


def _blank_to_na(raw: pd.Series) -> pd.Series:
    """Treat empty/whitespace-only strings as missing, like an empty Excel cell."""
    if raw.dtype == object or pd.api.types.is_string_dtype(raw):
        stripped = raw.astype("string").str.strip()
        return raw.where(stripped.ne("").fillna(True).astype(bool))
    return raw


def coerce_column(raw: pd.Series, col: Column) -> tuple[pd.Series, pd.Series]:
    """Return (typed values, mask of values that are present but unparseable)."""
    raw = _blank_to_na(raw)
    present = raw.notna()

    if col.type == "str":
        return raw.astype("string").str.strip(), _bool(False, raw.index)

    if col.type in ("int", "float"):
        num = pd.to_numeric(raw, errors="coerce")
        bad = present & num.isna()
        if col.type == "int":
            bad |= num.notna() & (num % 1 != 0)
            return num.where(~bad).astype("Int64"), _bool(bad, raw.index)
        return num.where(~bad).astype("Float64"), _bool(bad, raw.index)

    # format="mixed": each value is parsed on its own, so a CSV whose rows were written in different
    # formats (or an export mixing offsets) isn't rejected wholesale because of its first row.
    if col.type == "date":
        dt = pd.to_datetime(raw, errors="coerce", format="mixed")
        return dt.dt.normalize(), _bool(present & dt.isna(), raw.index)
    # Values without a zone are UTC (the platform standard; the workbook's timestamps carry none).
    dt = pd.to_datetime(raw, errors="coerce", format="mixed", utc=True)
    return dt, _bool(present & dt.isna(), raw.index)


def validate_table(
    raw: pd.DataFrame, spec: TableSpec, accepted_keys: Mapping[str, set[int]],
    existing: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, list[Issue]]:
    """Validate one sheet. Returns (accepted typed rows, issues). Rejected rows are excluded.

    `existing` (partial uploads): the table's current rows in the database. A unique value already used by
    another stored row is rejected, as is an id that belongs to a row the running system created.
    """
    df = pd.DataFrame(index=raw.index)
    bad_types: dict[str, pd.Series] = {}
    for col in spec.columns:
        df[col.name], bad_types[col.name] = coerce_column(raw[col.name], col)

    issues: list[Issue] = []
    rejected = _bool(False, df.index)

    def reject(mask: Any, rule: str, message: str, cols: tuple[str, ...], frame: pd.DataFrame = df,
               extra: dict | None = None) -> None:
        nonlocal rejected
        mask = _bool(mask, df.index)
        if mask.any():
            issues.extend(from_mask(frame, mask, entity=spec.name, pk=spec.pk, rule_code=rule,
                                    severity="error", action="rejected", message=message,
                                    detail_cols=cols, extra=extra, row_numbers=True))
            rejected |= mask

    for col in spec.columns:
        # Report the raw value that failed to parse, keyed by the (typed) primary key.
        frame = df.assign(**{col.name: raw[col.name]}) if col.name != spec.pk else raw
        reject(bad_types[col.name], "INVALID_TYPE", f"{col.name} is not a valid {col.type}",
               (col.name,), frame)

    for col in spec.columns:
        value = df[col.name]
        if col.required:
            reject(value.isna() & ~rejected, "REQUIRED_MISSING", f"{col.name} is required", (col.name,))
        if col.allowed is not None:
            reject(value.notna() & ~value.isin(col.allowed), "VALUE_NOT_ALLOWED",
                   f"{col.name} is not one of the allowed values", (col.name,),
                   extra={"allowed": list(col.allowed)})
        if col.min is not None or col.max is not None:
            out = _bool(False, df.index)
            if col.min is not None:
                out |= _bool(value < col.min, df.index)
            if col.max is not None:
                out |= _bool(value > col.max, df.index)
            reject(out, "OUT_OF_RANGE", f"{col.name} is out of range", (col.name,),
                   extra={"min": col.min, "max": col.max})

    for key in ((spec.pk,), *spec.unique):
        cols = list(key)
        complete = df[cols].notna().all(axis=1)
        # Every copy is rejected: with conflicting rows there is no safe way to pick a winner.
        reject(complete & df.duplicated(subset=cols, keep=False), "DUPLICATE_KEY",
               f"duplicate value for key ({', '.join(cols)})", tuple(cols))

    if existing is not None and len(existing):
        others = existing.loc[~existing[spec.pk].isin(df[spec.pk].dropna())]
        for key in spec.unique:
            cols = list(key)
            taken = pd.MultiIndex.from_frame(others[cols].dropna().astype(object))
            mask = pd.MultiIndex.from_frame(df[cols].astype(object)).isin(taken)
            reject(_bool(mask, df.index) & df[cols].notna().all(axis=1), "DUPLICATE_KEY",
                   f"({', '.join(cols)}) is already used by another stored {spec.name}", tuple(cols))
        if "source" in existing.columns:
            system = existing.loc[existing["source"] != "dataset", spec.pk]
            reject(df[spec.pk].isin(system), "DUPLICATE_KEY",
                   f"{spec.pk} belongs to a row the running system created", (spec.pk,))

    for fk in spec.fks:
        parent_keys = accepted_keys.get(fk.ref_table, set())
        reject(df[fk.column].notna() & ~df[fk.column].isin(parent_keys), "FK_ORPHAN",
               f"{fk.column} does not match an accepted {fk.ref_table}", (fk.column,))

    return df.loc[~rejected].copy(), issues
