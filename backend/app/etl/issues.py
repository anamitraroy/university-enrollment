from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal, cast

import numpy as np
import pandas as pd

Severity = Literal["error", "warning", "info"]   # info: flagged for review, not an error
Action = Literal["rejected", "flagged", "corrected"]


@dataclass(frozen=True)
class Issue:
    rule_code: str
    severity: Severity
    action: Action
    entity: str
    entity_id: int | None
    message: str
    details: dict[str, Any] = field(default_factory=dict)


def jsonable(value: Any) -> Any:
    """Convert pandas/numpy scalars to plain JSON-serializable Python values."""
    if value is None or value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, float) and np.isnan(value):
        return None
    if isinstance(value, np.generic):
        return jsonable(value.item())
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()
    return value


def from_mask(
    df: pd.DataFrame,
    mask: pd.Series,
    *,
    entity: str,
    pk: str,
    rule_code: str,
    severity: Severity,
    action: Action,
    message: str,
    detail_cols: tuple[str, ...] = (),
    extra: dict[str, Any] | None = None,
    row_numbers: bool = False,
) -> list[Issue]:
    """One issue per row of df where mask is true. With row_numbers, df's index is the file's row number
    and is kept in the details as "row", so a rejected row can be found in the file and in raw.source_row."""
    rows = df.loc[mask.fillna(False).astype(bool)]
    issues = []
    for index, row in rows.iterrows():
        entity_id = jsonable(row.get(pk))
        details = {c: jsonable(row.get(c)) for c in detail_cols}
        if row_numbers:
            details["row"] = int(cast(int, index))
        if extra:
            details.update(extra)
        issues.append(
            Issue(
                rule_code=rule_code,
                severity=severity,
                action=action,
                entity=entity,
                entity_id=int(entity_id) if isinstance(entity_id, (int, float)) else None,
                message=message,
                details=details,
            )
        )
    return issues
