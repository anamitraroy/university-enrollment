"""Delivery policy: which outcomes are retried, and how long to wait. Pure functions."""

import random
from dataclasses import dataclass
from typing import Literal

Decision = Literal["success", "retry", "fail"]

# Client errors that will fail the same way on every retry. 409 means the idempotency key was
# reused with a different payload: a bug on our side, never fixed by sending again.
NON_RETRYABLE = {400, 401, 403, 404, 405, 409, 410, 413, 415, 422}


@dataclass(frozen=True)
class Outcome:
    decision: Decision
    reason: str


def classify(status: int | None, error: str | None = None) -> Outcome:
    """status=None means no HTTP response at all (timeout, connection refused, DNS)."""
    if status is None:
        return Outcome("retry", error or "no response")
    if 200 <= status < 300:
        return Outcome("success", f"HTTP {status}")
    if status in NON_RETRYABLE:
        return Outcome("fail", f"HTTP {status} (not retryable){': ' + error if error else ''}")
    if status in (408, 429) or status >= 500:
        return Outcome("retry", f"HTTP {status}{': ' + error if error else ''}")
    return Outcome("fail", f"HTTP {status} (unexpected){': ' + error if error else ''}")


def backoff_seconds(attempt: int, base: float, cap: float, retry_after: float | None = None,
                    rng: random.Random | None = None) -> float:
    """Exponential backoff with equal jitter, honoring the server's Retry-After when it asks for longer.

    attempt 1 -> base*[0.5, 1], attempt 2 -> 2*base*[0.5, 1], ... capped at `cap`. Jitter spreads
    retries from many clients so they do not hit a recovering server in lockstep.
    """
    r = (rng or random).random()
    ceiling = min(cap, base * 2 ** max(attempt - 1, 0))
    delay = ceiling * (0.5 + r / 2)
    if retry_after is not None:
        delay = max(delay, min(retry_after, cap))
    return round(delay, 2)
