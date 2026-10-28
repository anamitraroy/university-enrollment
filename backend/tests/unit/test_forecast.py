import numpy as np
import pandas as pd
import pytest

from app.forecast.engine import build_forecast, run_backtest, select_model
from app.forecast.models import LastSameSeason, PooledRate, ShrunkCourseRate


def _frame(rows: list[tuple[int, int, int, int, int]]) -> pd.DataFrame:
    """rows: (course_id, term_seq, sections, capacity, demand)."""
    df = pd.DataFrame(rows, columns=["course_id", "term_seq", "sections", "capacity", "demand"])
    df["season"] = np.where(df["term_seq"] % 2 == 1, "Fall", "Spring")
    df["department_id"] = df["course_id"] % 3 + 1
    df["course_level"] = "Undergraduate"
    return df


def _noisy_pooled_world(seed: int = 7, terms: int = 5) -> pd.DataFrame:
    """Every section draws ~19 students regardless of course: the pattern found in the dataset."""
    rng = np.random.default_rng(seed)
    rows = []
    for course in range(1, 31):
        for seq in range(1, terms + 1):
            if rng.random() < 0.6:
                n = int(rng.integers(1, 4))
                rows.append((course, seq, n, 40 * n, int(rng.normal(19, 4, n).clip(1).sum())))
    return _frame(rows)


def test_pooled_rate_is_demand_per_section():
    m = PooledRate().fit(_frame([(1, 1, 2, 80, 40), (2, 1, 1, 40, 20)]))
    assert m.rate == pytest.approx(20.0)
    assert m.predict(_frame([(1, 2, 3, 120, 0)])).tolist() == [60.0]


def test_naive_prefers_same_season_then_last_offering():
    m = LastSameSeason().fit(_frame([(1, 1, 1, 40, 10), (1, 2, 1, 40, 30), (2, 2, 1, 40, 25)]))
    pred = m.predict(_frame([(1, 3, 1, 40, 0), (2, 3, 1, 40, 0)]))  # term 3 is Fall
    assert pred.tolist() == [10.0, 25.0]


def test_shrinkage_collapses_to_pooled_when_courses_do_not_differ():
    world = _noisy_pooled_world()
    shrunk = ShrunkCourseRate().fit(world)
    pooled = PooledRate().fit(world)
    target = world[world["term_seq"] == 5]
    assert np.allclose(shrunk.predict(target), pooled.predict(target), rtol=0.05)


def test_backtest_picks_pooled_model_over_naive_in_pooled_world():
    world = _noisy_pooled_world()
    bt = run_backtest(world, [2, 3, 4, 5])
    assert bt.metrics.loc["pooled_rate", "wape"] < bt.metrics.loc["last_same_season", "wape"]
    assert select_model(bt.metrics) in {"pooled_rate", "seasonal_pooled_rate", "shrunk_course_rate"}


def test_backtest_picks_course_history_when_courses_really_differ():
    rows = [(c, s, 1, 100, 10 * c) for c in range(1, 8) for s in range(1, 6)]  # stable, very different courses
    bt = run_backtest(_frame(rows), [2, 3, 4, 5])
    assert select_model(bt.metrics) in {"shrunk_course_rate", "course_mean", "last_same_season"}


def test_forecast_ignores_target_term_registrations():
    world = _noisy_pooled_world(terms=6)
    a = build_forecast(world, 6, [1, 2, 3, 4, 5])
    changed = world.copy()
    changed.loc[changed["term_seq"] == 6, "demand"] *= 10
    b = build_forecast(changed, 6, [1, 2, 3, 4, 5])
    assert a.courses["predicted"].tolist() == b.courses["predicted"].tolist()
    assert (b.courses["current_registrations"] > a.courses["current_registrations"]).any()


def test_interval_and_recommendations_are_consistent():
    out = build_forecast(_noisy_pooled_world(terms=6), 6, [1, 2, 3, 4, 5])
    c = out.courses
    assert (c["lower_bound"] <= c["predicted"]).all() and (c["predicted"] <= c["upper_bound"]).all()
    assert 0.6 <= out.backtest["interval"]["backtest_coverage"] <= 0.95
    over = c["upper_bound"] > c["capacity"]
    assert (c.loc[over, "risk_flag"] == "over_capacity").all()
    assert (c["recommended_sections"] >= 1).all()
    # Departments are sums of their courses.
    assert out.departments["predicted"].sum() == pytest.approx(c["predicted"].sum(), abs=0.5)


def test_dataset_backtest_beats_naive_baseline(sheets):
    from app.etl.pipeline import process

    f = process(sheets).frames
    e, s, t, c = f["enrollment"], f["section"], f["term"], f["course"]
    seeking = e["enrollment_status"].isin(["Enrolled", "Completed", "Waitlisted"])
    demand = e.assign(d=seeking).groupby("section_id")["d"].sum()
    sec = s.merge(demand, left_on="section_id", right_index=True, how="left").fillna({"d": 0})
    ct = (sec.groupby(["course_id", "term_id"])
          .agg(sections=("section_id", "count"), capacity=("capacity", "sum"), demand=("d", "sum")).reset_index()
          .merge(c[["course_id", "department_id", "course_level"]], on="course_id")
          .merge(t[["term_id", "season", "term_seq", "status"]], on="term_id"))
    ct = ct.astype({"course_id": int, "sections": int, "capacity": int, "demand": int, "department_id": int,
                    "term_seq": int, "season": str})
    closed = sorted(int(x) for x in ct.loc[ct["status"] == "Closed", "term_seq"].unique())
    out = build_forecast(ct, 6, closed)
    cands = {m["model"]: m for m in out.backtest["candidates"]}
    assert out.model_name == "pooled_rate"
    assert cands["pooled_rate"]["wape"] < 0.5 * cands["last_same_season"]["wape"]
