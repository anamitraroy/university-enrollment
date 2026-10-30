"""Backtest the candidate models, pick the most accurate, and produce the forecast.

Pure functions over DataFrames; no database access, so the whole method is unit-testable.

Method
  1. Rolling-origin backtest: for each closed term that has earlier history, fit every candidate
     on the terms before it and predict it. Errors are pooled over all held-out course-terms.
  2. Select the candidate with the lowest WAPE (ties go to the simpler model).
  3. Prediction interval (80%): empirical quantiles of the selected model's backtest residuals,
     scaled by sqrt(sections) because the noise in a total grows with the number of sections.
  4. Recommendations: sections needed at the scheduled section size to seat the upper bound,
     and a risk flag comparing the forecast with scheduled capacity.
"""

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from app.forecast.models import BASELINE, CANDIDATES, Model

Z80 = 1.2815515655446004          # two-sided 80% normal interval half-width, in sd units
UNDER_UTILIZED_BELOW = 0.5          # forecast below half of scheduled capacity


@dataclass
class Backtest:
    predictions: pd.DataFrame     # model, term_seq, course_id, sections, actual, predicted
    metrics: pd.DataFrame         # one row per model: mae, rmse, wape, bias, n
    holdout_terms: list[int]


@dataclass
class ForecastOutput:
    model_name: str
    params: dict
    backtest: dict
    courses: pd.DataFrame         # one row per course scheduled in the target term
    departments: pd.DataFrame


def run_backtest(history: pd.DataFrame, holdout_seqs: list[int]) -> Backtest:
    frames = []
    used = []
    for seq in holdout_seqs:
        train, test = history[history["term_seq"] < seq], history[history["term_seq"] == seq]
        if train.empty or test.empty:
            continue
        used.append(seq)
        for factory in CANDIDATES:
            model = factory().fit(train)
            frames.append(pd.DataFrame({
                "model": model.name, "term_seq": seq, "course_id": test["course_id"].to_numpy(),
                "sections": test["sections"].to_numpy(), "actual": test["demand"].to_numpy(dtype=float),
                "predicted": model.predict(test).to_numpy(dtype=float),
            }))
    if not frames:
        raise ValueError("not enough closed terms to backtest: need at least two")
    preds = pd.concat(frames, ignore_index=True)
    preds["error"] = preds["predicted"] - preds["actual"]

    order = [f().name for f in CANDIDATES]
    preds["abs_error"] = preds["error"].abs()
    by_model = preds.groupby("model")
    actual = by_model["actual"].sum()
    metrics = pd.DataFrame({
        "mae": by_model["abs_error"].mean(),
        "rmse": np.sqrt((preds["error"] ** 2).groupby(preds["model"]).mean()),
        "wape": by_model["abs_error"].sum() / actual.where(actual != 0),  # NaN when there is no demand
        "bias": by_model["error"].mean(),
        "n": by_model.size().astype(float),
    }).reindex(order)
    return Backtest(predictions=preds, metrics=metrics, holdout_terms=used)


def select_model(metrics: pd.DataFrame) -> str:
    """Lowest WAPE; the stable sort keeps the simpler model on ties (metrics are in CANDIDATES order)."""
    return str(metrics.sort_values("wape", kind="stable").index[0])


def interval_quantiles(preds: pd.DataFrame, model_name: str) -> tuple[float, float, float]:
    """(q10, q90) of residuals per sqrt(section), and the share of backtest actuals inside the band."""
    p = preds[preds["model"] == model_name]
    scaled = (p["actual"] - p["predicted"]) / np.sqrt(p["sections"])
    q10, q90 = float(scaled.quantile(0.10)), float(scaled.quantile(0.90))
    lower = p["predicted"] + q10 * np.sqrt(p["sections"])
    upper = p["predicted"] + q90 * np.sqrt(p["sections"])
    coverage = float(((p["actual"] >= lower) & (p["actual"] <= upper)).mean())
    return q10, q90, coverage


def _risk(predicted: pd.Series, upper: pd.Series, capacity: pd.Series) -> pd.Series:
    flag = pd.Series("ok", index=predicted.index, dtype=object)
    flag[predicted < UNDER_UTILIZED_BELOW * capacity] = "under_utilized"
    flag[upper > capacity] = "over_capacity"
    return flag


def build_forecast(frame: pd.DataFrame, target_seq: int, closed_seqs: list[int]) -> ForecastOutput:
    """frame: all course × term rows (from analytics.mv_course_term_enrollment).

    Trains on closed terms before the target only; target-term `demand` is used solely as
    'registered so far', never as a model input.
    """
    history = frame[frame["term_seq"].isin(closed_seqs) & (frame["term_seq"] < target_seq)]
    target = frame[frame["term_seq"] == target_seq].copy()
    holdouts = sorted(s for s in history["term_seq"].unique() if s > history["term_seq"].min())

    bt = run_backtest(history, holdouts)
    chosen_name = select_model(bt.metrics)
    factory = next(f for f in CANDIDATES if f().name == chosen_name)
    model: Model = factory().fit(history)
    baseline: Model = BASELINE().fit(history)
    q10, q90, coverage = interval_quantiles(bt.predictions, chosen_name)

    root_n = np.sqrt(target["sections"].astype(float))
    target["predicted"] = model.predict(target).round(1)
    target["lower_bound"] = (target["predicted"] + q10 * root_n).clip(lower=0).round(1)
    target["upper_bound"] = (target["predicted"] + q90 * root_n).round(1)
    target["baseline"] = baseline.predict(target).round(1)
    target["current_registrations"] = target["demand"].astype(int)
    seats_per_section = target["capacity"] / target["sections"]
    target["recommended_sections"] = np.maximum(1, np.ceil(target["upper_bound"] / seats_per_section)).astype(int)
    target["risk_flag"] = _risk(target["predicted"], target["upper_bound"], target["capacity"])

    courses = target[["course_id", "department_id", "sections", "capacity", "predicted", "lower_bound",
                      "upper_bound", "baseline", "current_registrations", "recommended_sections",
                      "risk_flag"]].reset_index(drop=True)

    # Departments: sum the courses; combine interval widths as independent normal errors.
    sd = (courses["upper_bound"] - courses["lower_bound"]) / (2 * Z80)
    dept = (courses.assign(var=sd**2)
            .groupby("department_id")
            .agg(sections=("sections", "sum"), capacity=("capacity", "sum"), predicted=("predicted", "sum"),
                 baseline=("baseline", "sum"), current_registrations=("current_registrations", "sum"),
                 recommended_sections=("recommended_sections", "sum"), var=("var", "sum"))
            .reset_index())
    dept["lower_bound"] = (dept["predicted"] - Z80 * np.sqrt(dept["var"])).clip(lower=0).round(1)
    dept["upper_bound"] = (dept["predicted"] + Z80 * np.sqrt(dept["var"])).round(1)
    dept["predicted"] = dept["predicted"].round(1)
    dept["baseline"] = dept["baseline"].round(1)
    dept["risk_flag"] = _risk(dept["predicted"], dept["upper_bound"], dept["capacity"])
    dept = dept.drop(columns="var")

    candidates = [
        {"model": name, "description": next(f().description for f in CANDIDATES if f().name == name),
         **{k: (None if pd.isna(v) else round(float(v), 4)) for k, v in row.items()}}
        for name, row in bt.metrics.iterrows()
    ]
    return ForecastOutput(
        model_name=chosen_name,
        params={k: v for k, v in vars(model).items() if isinstance(v, (int, float, str)) and k != "name"
                and k != "description" and not (isinstance(v, float) and math.isinf(v))},
        backtest={
            "method": "rolling-origin: fit on terms before each held-out closed term, predict it",
            "holdout_term_seqs": [int(s) for s in bt.holdout_terms],
            "train_term_seqs": sorted(int(s) for s in history["term_seq"].unique()),
            "selected": chosen_name,
            "baseline": baseline.name,
            "candidates": candidates,
            "interval": {"level": 0.8, "q10_per_sqrt_section": round(q10, 3),
                         "q90_per_sqrt_section": round(q90, 3), "backtest_coverage": round(coverage, 3)},
        },
        courses=courses,
        departments=dept,
    )
