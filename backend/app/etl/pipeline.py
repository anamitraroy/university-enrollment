"""Pure transformation from raw sheets to load-ready frames. No database access."""

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from app.etl.issues import Issue
from app.etl.quality import run_quality_rules
from app.etl.spec import TABLES
from app.etl.transform import derive_integration_events, derive_terms
from app.etl.validate import validate_table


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


def process(sheets: dict[str, pd.DataFrame]) -> PipelineResult:
    frames: dict[str, pd.DataFrame] = {}
    issues: list[Issue] = []
    accepted_keys: dict[str, set[int]] = {}
    stats: dict[str, dict[str, int]] = {}

    for name, spec in TABLES.items():  # parents first, so FK checks see final parent keys
        df, found = validate_table(sheets[name], spec, accepted_keys)
        issues += found
        if name == "term":
            df, found = derive_terms(df)
            issues += found
        elif name == "integration_event":
            df = derive_integration_events(df)
        frames[name] = df
        accepted_keys[name] = set(df[spec.pk].astype(int))
        stats[name] = {"read": len(sheets[name]), "accepted": len(df), "rejected": len(sheets[name]) - len(df)}

    frames, found = run_quality_rules(frames)
    issues += found
    return PipelineResult(frames=frames, issues=issues, stats=stats)
