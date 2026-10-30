import contextlib

import pytest

pytest.importorskip("prometheus_client")
pytest.importorskip("sqlalchemy")

SNAPSHOT = {
    "etl": {"last_batch": {"status": "succeeded", "rows_rejected": 0}, "last_success_ts": 1_793_000_000.0},
    "data_quality": {"rules": [{"rule_code": "SECTION_OVER_CAPACITY", "action": "flagged", "findings": 11}]},
    "outbox": {"by_status": {"pending": 2, "in_flight": 0, "delivered": 5, "failed": 1},
               "oldest_undelivered_age_s": 42.0},
    "integration": {"attempts": {"SUCCESS": 6, "RETRYING": 4}},
    "forecast": {"model_name": "pooled_rate", "wape": 0.1664, "finished_ts": 1_793_000_100.0},
    "auth": {"active_sessions": 3, "failed_logins_24h": 7, "locked_accounts": 0},
    "lms": {"last_success_ts": 1_793_000_200.0, "consecutive_failures": 2, "events_received": 450,
            "events_rejected": 9},
    "ingest": {"by_status_24h": {"queued": 0, "loading": 0, "succeeded": 3, "failed": 1, "invalid": 0,
                                 "duplicate": 1}, "oldest_waiting_age_s": None},
    "assistant": {"answered_24h": 12, "failed_24h": 1, "tokens_24h": 34_000},
}


def test_metrics_expose_request_and_state_series(monkeypatch):
    from app import db as db_module
    from app import metrics, ops

    class Engine:
        def connect(self):
            return contextlib.nullcontext()

    monkeypatch.setattr(db_module, "get_engine", Engine)
    monkeypatch.setattr(ops, "snapshot", lambda conn: SNAPSHOT)
    metrics.observe_request("GET", "/api/v1/courses/{course_id}", 200, 0.012)
    body = metrics.render()[0].decode()
    assert 'enrollment_http_requests_total{method="GET",route="/api/v1/courses/{course_id}",status="200"}' in body
    assert "enrollment_db_up 1.0" in body
    assert 'enrollment_outbox_items{status="pending"} 2.0' in body
    assert 'enrollment_data_quality_findings{action="flagged",rule="SECTION_OVER_CAPACITY"} 11.0' in body
    assert 'enrollment_forecast_backtest_wape{model="pooled_rate"} 0.1664' in body
    assert "enrollment_lms_sync_last_success_timestamp_seconds 1.7930002e+09" in body
    assert "enrollment_lms_sync_consecutive_failures 2.0" in body
    assert 'enrollment_lms_events_total{outcome="stored"} 450.0' in body
    assert 'enrollment_lms_events_total{outcome="rejected"} 9.0' in body
    assert 'enrollment_ingestions_24h{status="failed"} 1.0' in body
    assert "enrollment_ingest_oldest_waiting_age_seconds 0.0" in body
    assert 'enrollment_assistant_requests_24h{status="answered"} 12.0' in body
    assert "enrollment_assistant_tokens_24h 34000.0" in body


def test_metrics_report_db_down_instead_of_failing(monkeypatch):
    from app import db as db_module
    from app import metrics

    def broken():
        raise RuntimeError("database unreachable")

    monkeypatch.setattr(db_module, "get_engine", broken)
    assert "enrollment_db_up 0.0" in metrics.render()[0].decode()
