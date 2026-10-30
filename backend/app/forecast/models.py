"""Candidate demand models. Each predicts a course's demand in a term from history only.

Input frames have one row per course × term offered, with columns:
  course_id, department_id, course_level, term_seq, season, sections, capacity, demand
For prediction, `sections` (scheduled for the target term) is known; `demand` is not used.

The candidates run from simple to course-specific. The backtest decides which one is used,
so the choice rests on measured accuracy rather than on which model sounds best.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np
import pandas as pd


class Model(Protocol):
    name: str
    description: str

    def fit(self, history: pd.DataFrame) -> "Model": ...
    def predict(self, target: pd.DataFrame) -> pd.Series: ...


def pooled_rate(history: pd.DataFrame) -> float:
    """Demand per scheduled section across every course and term in the history."""
    sections = float(history["sections"].sum())
    return float(history["demand"].sum()) / sections if sections else 0.0



def _by_course(values: pd.Series) -> dict[int, float]:
    """{course_id: value} from a Series indexed by course_id (pandas types index labels as Hashable)."""
    return {int(c): float(v) for c, v in zip(values.index.to_list(), values.to_list(), strict=True)}

@dataclass
class PooledRate:
    name: str = "pooled_rate"
    description: str = "Sections scheduled × demand per section pooled across all courses"
    rate: float = 0.0

    def fit(self, history: pd.DataFrame) -> "PooledRate":
        self.rate = pooled_rate(history)
        return self

    def predict(self, target: pd.DataFrame) -> pd.Series:
        return target["sections"].astype(float) * self.rate


@dataclass
class SeasonalPooledRate:
    name: str = "seasonal_pooled_rate"
    description: str = "Sections scheduled × demand per section pooled by season (Fall / Spring)"
    rates: dict[str, float] = field(default_factory=dict)
    fallback: float = 0.0

    def fit(self, history: pd.DataFrame) -> "SeasonalPooledRate":
        self.fallback = pooled_rate(history)
        self.rates = {str(s): pooled_rate(g) for s, g in history.groupby("season")}
        return self

    def predict(self, target: pd.DataFrame) -> pd.Series:
        rate = target["season"].map(self.rates).astype(float).fillna(self.fallback)
        return target["sections"].astype(float) * rate


@dataclass
class ShrunkCourseRate:
    """Each course's own demand per section, shrunk toward the pooled rate (empirical Bayes).

    Shrinkage strength k = within-course variance / between-course variance. When courses do
    not genuinely differ (between-course variance ~ 0), k is large and this becomes PooledRate.
    """

    name: str = "shrunk_course_rate"
    description: str = "Course's own demand per section, shrunk toward the pooled rate by how much courses differ"
    pooled: float = 0.0
    course_rates: dict[int, float] = field(default_factory=dict)
    k: float = float("inf")

    def fit(self, history: pd.DataFrame) -> "ShrunkCourseRate":
        self.pooled = pooled_rate(history)
        per_course = history.groupby("course_id")[["demand", "sections"]].sum()
        # Within-course variance of demand for one section, from residuals against the pooled rate.
        resid = history["demand"] - self.pooled * history["sections"]
        sigma2 = float((resid**2 / history["sections"]).mean()) if len(history) else 0.0
        raw = per_course["demand"] / per_course["sections"]
        tau2 = max(0.0, float(raw.var(ddof=1)) - float((sigma2 / per_course["sections"]).mean())) \
            if len(per_course) > 1 else 0.0
        self.k = sigma2 / tau2 if tau2 > 0 else float("inf")
        if np.isinf(self.k):
            self.course_rates = {}
        else:
            shrunk = (per_course["demand"] + self.k * self.pooled) / (per_course["sections"] + self.k)
            self.course_rates = _by_course(shrunk)
        return self

    def predict(self, target: pd.DataFrame) -> pd.Series:
        rate = target["course_id"].map(self.course_rates).astype(float).fillna(self.pooled)
        return target["sections"].astype(float) * rate


@dataclass
class CourseMean:
    name: str = "course_mean"
    description: str = "Average demand of the course's past offerings (ignores sections scheduled)"
    means: dict[int, float] = field(default_factory=dict)
    pooled: float = 0.0

    def fit(self, history: pd.DataFrame) -> "CourseMean":
        self.pooled = pooled_rate(history)
        self.means = _by_course(history.groupby("course_id")["demand"].mean())
        return self

    def predict(self, target: pd.DataFrame) -> pd.Series:
        fallback = target["sections"].astype(float) * self.pooled
        return target["course_id"].map(self.means).astype(float).fillna(fallback)


@dataclass
class LastSameSeason:
    name: str = "last_same_season"
    description: str = "Naive: demand at the course's last offering in the same season, else its last offering"
    same_season: dict[tuple[int, str], float] = field(default_factory=dict)
    last_any: dict[int, float] = field(default_factory=dict)
    pooled: float = 0.0

    def fit(self, history: pd.DataFrame) -> "LastSameSeason":
        self.pooled = pooled_rate(history)
        ordered = history.sort_values("term_seq")
        last = ordered.groupby(["course_id", "season"])["demand"].last()
        self.same_season = {(int(c), str(s)): float(d) for (c, s), d in zip(last.index.to_list(), last.to_list(),
                                                                           strict=True)}
        self.last_any = _by_course(ordered.groupby("course_id")["demand"].last())
        return self

    def predict(self, target: pd.DataFrame) -> pd.Series:
        def one(row: pd.Series) -> float:
            key = (int(row["course_id"]), str(row["season"]))
            if key in self.same_season:
                return self.same_season[key]
            if int(row["course_id"]) in self.last_any:
                return self.last_any[int(row["course_id"])]
            return float(row["sections"]) * self.pooled
        return target.apply(one, axis=1).astype(float) if len(target) else pd.Series(dtype=float)


# Simplest first: on equal backtest error the earlier (simpler) model wins.
CANDIDATES: tuple[Callable[[], Model], ...] = (
    PooledRate, SeasonalPooledRate, ShrunkCourseRate, CourseMean, LastSameSeason,
)
BASELINE: Callable[[], Model] = LastSameSeason
