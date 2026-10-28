import random

import pytest

from app.integration.outbox import build_capacity_plan, idempotency_key_for_run
from app.integration.policy import backoff_seconds, classify


@pytest.mark.parametrize("status, decision", [
    (200, "success"), (201, "success"),
    (429, "retry"), (408, "retry"), (500, "retry"), (502, "retry"), (503, "retry"), (504, "retry"),
    (None, "retry"),                       # timeout / connection error
    (400, "fail"), (401, "fail"), (409, "fail"), (422, "fail"),
    (418, "fail"),                         # unexpected 4xx: do not hammer
])
def test_classify(status, decision):
    assert classify(status).decision == decision


def test_backoff_grows_exponentially_with_jitter_and_cap():
    rng = random.Random(1)
    delays = [backoff_seconds(n, base=2, cap=60, rng=rng) for n in range(1, 8)]
    ceilings = [2, 4, 8, 16, 32, 60, 60]
    for d, c in zip(delays, ceilings, strict=True):
        assert c / 2 <= d <= c


def test_backoff_honors_retry_after_but_not_beyond_cap():
    rng = random.Random(1)
    assert backoff_seconds(1, base=2, cap=60, retry_after=10, rng=rng) == 10
    assert backoff_seconds(1, base=2, cap=60, retry_after=3600, rng=rng) == 60


def test_idempotency_key_is_deterministic_per_run():
    assert idempotency_key_for_run(7) == idempotency_key_for_run(7) != idempotency_key_for_run(8)


def test_capacity_plan_payload_shape():
    run = {"forecast_run_id": 3, "target_term_id": 6, "target_term_name": "Spring 2027", "model_name": "pooled_rate",
           "created_at": "2026-10-28T20:00:00+00:00",
           "courses": [{"entity_id": 1, "code": "CS 110", "name": "Algorithms", "department_name": "Computer Science",
                        "sections": 1, "capacity": 20, "predicted": 19.0, "lower_bound": 13.2, "upper_bound": 24.3,
                        "recommended_sections": 2, "risk_flag": "over_capacity"}]}
    plan = build_capacity_plan(run)
    assert plan["term_id"] == 6 and plan["courses"][0]["code"] == "CS 110"
    assert plan["courses"][0]["forecast_high"] == 24.3
