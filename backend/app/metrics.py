"""Prometheus metrics, served at /metrics on the API port (not exposed through the public web server).

Two kinds:
  * request metrics, recorded by the middleware: counts and latency per route template (route
    templates rather than raw paths, so /courses/1 and /courses/2 share one series)
  * state gauges read from the database at scrape time (ETL freshness, data quality, outbox
    backlog, forecast accuracy, sign-in activity), from the same queries as the Ops page
"""

from collections.abc import Iterator

from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Histogram, generate_latest
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily, Metric
from prometheus_client.registry import Collector

from app.core.logging import get_logger

log = get_logger("metrics")
REGISTRY = CollectorRegistry()

HTTP_REQUESTS = Counter("enrollment_http_requests_total", "HTTP requests handled by the API",
                        ["method", "route", "status"], registry=REGISTRY)
HTTP_LATENCY = Histogram("enrollment_http_request_duration_seconds", "API request latency",
                         ["method", "route"], registry=REGISTRY,
                         buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0))


def observe_request(method: str, route: str, status: int, seconds: float) -> None:
    HTTP_REQUESTS.labels(method, route, str(status)).inc()
    HTTP_LATENCY.labels(method, route).observe(seconds)


class DatabaseStateCollector(Collector):
    """Reads the operational snapshot on each scrape. A failed query reports db_up=0, not an error."""

    def collect(self) -> Iterator[Metric]:
        from app.db import get_engine
        from app.ops import snapshot

        up = GaugeMetricFamily("enrollment_db_up", "1 if the metrics queries succeeded")
        try:
            with get_engine().connect() as conn:
                snap = snapshot(conn)
        except Exception:
            log.exception("metrics.snapshot_failed")
            up.add_metric([], 0)
            yield up
            return
        up.add_metric([], 1)
        yield up

        etl = snap["etl"]
        g = GaugeMetricFamily("enrollment_etl_last_success_timestamp_seconds", "Unix time of the last successful load")
        if etl["last_success_ts"] is not None:
            g.add_metric([], etl["last_success_ts"])
        yield g
        last = etl["last_batch"] or {}
        g = GaugeMetricFamily("enrollment_etl_last_batch_failed", "1 if the most recent load failed")
        g.add_metric([], 1 if last.get("status") == "failed" else 0)
        yield g
        g = GaugeMetricFamily("enrollment_etl_rows_rejected", "Rows rejected by validation in the most recent load")
        g.add_metric([], last.get("rows_rejected", 0))
        yield g

        g = GaugeMetricFamily("enrollment_data_quality_findings", "Findings in the latest successful load",
                              labels=["rule", "action"])
        for r in snap["data_quality"]["rules"]:
            g.add_metric([r["rule_code"], r["action"]], r["findings"])
        yield g

        g = GaugeMetricFamily("enrollment_outbox_items", "Outbox rows by delivery status", labels=["status"])
        for status, n in snap["outbox"]["by_status"].items():
            g.add_metric([status], n)
        yield g
        g = GaugeMetricFamily("enrollment_outbox_oldest_undelivered_age_seconds",
                              "Age of the oldest pending or in-flight delivery (0 if none)")
        g.add_metric([], snap["outbox"]["oldest_undelivered_age_s"] or 0)
        yield g
        c = CounterMetricFamily("enrollment_integration_attempts", "SIS delivery attempts by this app",
                                labels=["result"])
        for result, n in snap["integration"]["attempts"].items():
            c.add_metric([result], n)
        yield c

        lms = snap["lms"]
        g = GaugeMetricFamily("enrollment_lms_sync_last_success_timestamp_seconds",
                              "Unix time of the last successful LMS page fetch (0 if never)")
        g.add_metric([], lms["last_success_ts"] or 0)
        yield g
        g = GaugeMetricFamily("enrollment_lms_sync_consecutive_failures", "LMS page fetches failed in a row")
        g.add_metric([], lms["consecutive_failures"])
        yield g
        c = CounterMetricFamily("enrollment_lms_events", "LMS activity events stored or rejected by the sync",
                                labels=["outcome"])
        c.add_metric(["stored"], lms["events_received"])
        c.add_metric(["rejected"], lms["events_rejected"])
        yield c

        ing = snap["ingest"]
        g = GaugeMetricFamily("enrollment_ingestions_24h", "Landing-zone files received in the last 24 h, by outcome",
                              labels=["status"])
        for status, n in ing["by_status_24h"].items():
            g.add_metric([status], n)
        yield g
        g = GaugeMetricFamily("enrollment_ingest_oldest_waiting_age_seconds",
                              "Age of the oldest landing-zone file not yet loaded (0 if none)")
        g.add_metric([], ing["oldest_waiting_age_s"] or 0)
        yield g
        ai = snap["assistant"]
        g = GaugeMetricFamily("enrollment_assistant_requests_24h", "Assistant questions and summaries, last 24 h",
                              labels=["status"])
        g.add_metric(["answered"], ai["answered_24h"])
        g.add_metric(["failed"], ai["failed_24h"])
        yield g
        g = GaugeMetricFamily("enrollment_assistant_tokens_24h", "LLM tokens used in the last 24 h")
        g.add_metric([], ai["tokens_24h"])
        yield g

        fc = snap["forecast"]
        g = GaugeMetricFamily("enrollment_forecast_backtest_wape", "Backtest WAPE of the latest forecast",
                              labels=["model"])
        g2 = GaugeMetricFamily("enrollment_forecast_last_success_timestamp_seconds", "Unix time of the latest forecast")
        if fc:
            if fc["wape"] is not None:
                g.add_metric([fc["model_name"]], fc["wape"])
            if fc["finished_ts"] is not None:
                g2.add_metric([], fc["finished_ts"])
        yield g
        yield g2

        auth = snap["auth"]
        for name, key, doc in (("enrollment_auth_active_sessions", "active_sessions", "Live sessions"),
                               ("enrollment_auth_failed_logins_24h", "failed_logins_24h", "Failed sign-ins, 24 h"),
                               ("enrollment_auth_locked_accounts", "locked_accounts", "Currently locked accounts"),
                               ("enrollment_auth_active_api_keys", "active_api_keys", "Usable API keys")):
            g = GaugeMetricFamily(name, doc)
            g.add_metric([], auth.get(key, 0))
            yield g


REGISTRY.register(DatabaseStateCollector())


def render() -> tuple[bytes, str]:
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
