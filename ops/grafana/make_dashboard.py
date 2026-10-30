"""Generates the Grafana dashboard ops/grafana/dashboards/enrollment.json. This script is the source.

    make dashboard                                   # regenerate the JSON after editing this file
    python3 ops/grafana/make_dashboard.py --check    # exit 1 if the JSON is out of date (CI, make lint)

Grafana loads the JSON read-only (provisioning), so the dashboard always matches the repository.
To prototype a panel, use "Save as" in Grafana for an editable copy, then add the panel here with
the helpers below. Standard library only.

Layout: Grafana's grid is 24 columns wide; gridPos is x, y (rows of about 30 px), w, h.
"""

import argparse
import json
import pathlib
import sys

OUT = pathlib.Path(__file__).resolve().parent / "dashboards" / "enrollment.json"

DS = {"type": "prometheus", "uid": "prometheus"}
panels, next_id = [], [1]

def pid():
    next_id[0] += 1
    return next_id[0]

def target(expr, legend="", instant=False, fmt="time_series", ref="A"):
    t = {"refId": ref, "datasource": DS, "expr": expr, "legendFormat": legend, "range": not instant, "instant": instant}
    if fmt != "time_series":
        t["format"] = fmt
    return t

def thresholds(*steps):
    return {"mode": "absolute", "steps": [{"color": c, "value": v} for c, v in steps]}

def stat(title, expr, x, w, unit="none", th=None, mappings=None, desc="", decimals=None):
    d = {"unit": unit, "thresholds": th or thresholds(("green", None)), "color": {"mode": "thresholds"}}
    if mappings:
        d["mappings"] = mappings
    if decimals is not None:
        d["decimals"] = decimals
    panels.append({"id": pid(), "type": "stat", "title": title, "description": desc, "datasource": DS,
                   "gridPos": {"h": 4, "w": w, "x": x, "y": 0}, "targets": [target(expr, instant=True)],
                   "fieldConfig": {"defaults": d, "overrides": []},
                   "options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                               "colorMode": "background", "graphMode": "none", "textMode": "value",
                               "justifyMode": "center", "orientation": "auto"}})

def row(title, y):
    panels.append({"id": pid(), "type": "row", "title": title, "collapsed": False, "panels": [],
                   "gridPos": {"h": 1, "w": 24, "x": 0, "y": y}})

def series(title, targets, x, y, w, h, unit="none", desc="", draw="line", stack=False, overrides=None):
    custom = {"drawStyle": draw, "lineWidth": 2, "fillOpacity": 10 if draw == "line" else 80, "showPoints": "never",
              "spanNulls": True, "stacking": {"mode": "normal" if stack else "none", "group": "A"}}
    panels.append({"id": pid(), "type": "timeseries", "title": title, "description": desc, "datasource": DS,
                   "gridPos": {"h": h, "w": w, "x": x, "y": y}, "targets": targets,
                   "fieldConfig": {"defaults": {"unit": unit, "custom": custom, "color": {"mode": "palette-classic"}},
                                   "overrides": overrides or []},
                   "options": {"legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
                               "tooltip": {"mode": "multi", "sort": "desc"}}})

def color_by_name(name, color):
    return {"matcher": {"id": "byName", "options": name},
            "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": color}}]}

UP_DOWN = [{"type": "value", "options": {"0": {"text": "Down", "color": "red", "index": 0},
                                          "1": {"text": "Up", "color": "green", "index": 1}}}]
OK_FAILED = [{"type": "value", "options": {"0": {"text": "OK", "color": "green", "index": 0},
                                            "1": {"text": "Failed", "color": "red", "index": 1}}}]

# ---- headline (y = 0)
stat("Database", "enrollment_db_up", 0, 3, mappings=UP_DOWN, desc="1 when the API's metrics queries succeed")
stat("Since last successful load", "time() - enrollment_etl_last_success_timestamp_seconds", 3, 4, unit="s",
     th=thresholds(("green", None), ("orange", 86400), ("red", 172800)))
stat("Last load", "enrollment_etl_last_batch_failed", 7, 3, mappings=OK_FAILED)
stat("SIS deliveries waiting", 'sum(enrollment_outbox_items{status=~"pending|in_flight"})', 10, 3,
     th=thresholds(("green", None), ("orange", 5), ("red", 20)))
stat("Failed SIS deliveries", 'enrollment_outbox_items{status="failed"}', 13, 3,
     th=thresholds(("green", None), ("red", 1)), desc="Need an admin's Retry on the Integrations page")
stat("Forecast error (WAPE)", "max(enrollment_forecast_backtest_wape)", 16, 4, unit="percentunit", decimals=1,
     th=thresholds(("green", None), ("orange", 0.25), ("red", 0.30)), desc="Backtest error of the selected model")
stat("Active sessions", "enrollment_auth_active_sessions", 20, 4, th=thresholds(("blue", None)))

# ---- API
row("API", 4)
series("Requests per second by route",
       [target("sum by (route) (rate(enrollment_http_requests_total[5m]))", "{{route}}")], 0, 5, 12, 8, unit="reqps")
series("Latency p95 by route",
       [target("histogram_quantile(0.95, sum by (le, route) "
               "(rate(enrollment_http_request_duration_seconds_bucket[5m])))",
               "{{route}}")], 12, 5, 12, 8, unit="s")
series("Error ratio",
       [target('sum(rate(enrollment_http_requests_total{status=~"5.."}[5m])) '
               '/ sum(rate(enrollment_http_requests_total[5m]))',
               "5xx", ref="A"),
        target('sum(rate(enrollment_http_requests_total{status=~"4.."}[5m])) '
               '/ sum(rate(enrollment_http_requests_total[5m]))',
               "4xx", ref="B")],
       0, 13, 12, 7, unit="percentunit",
       desc="4xx includes expected answers such as 401 before sign-in",
       overrides=[color_by_name("5xx", "red"), color_by_name("4xx", "orange")])
panels.append({"id": pid(), "type": "table", "title": "Firing alerts", "datasource": DS,
               "description": "Rules in ops/prometheus/alerts.yml currently firing",
               "gridPos": {"h": 7, "w": 12, "x": 12, "y": 13},
               "targets": [target('ALERTS{alertstate="firing"}', instant=True, fmt="table")],
               "transformations": [{"id": "organize", "options": {
                   "excludeByName": {"Time": True, "Value": True, "__name__": True, "alertstate": True,
                                     "instance": True, "job": True, "environment": True},
                   "indexByName": {"alertname": 0, "severity": 1},
                   "renameByName": {"alertname": "Alert", "severity": "Severity"}}}],
               "fieldConfig": {"defaults": {}, "overrides": []},
               "options": {"showHeader": True, "footer": {"show": False}}})

# ---- integration
row("SIS integration", 20)
series("Outbox items by status", [target("enrollment_outbox_items", "{{status}}")], 0, 21, 8, 8,
       overrides=[color_by_name("delivered", "green"), color_by_name("failed", "red"),
                  color_by_name("pending", "blue"), color_by_name("in_flight", "orange")])
series("Oldest undelivered item", [target("enrollment_outbox_oldest_undelivered_age_seconds", "age")], 8, 21, 8, 8,
       unit="s", desc="Alert SisDeliveryBacklogOld fires above 15 minutes")
series("Delivery attempts (per 5 min)",
       [target("sum by (result) (increase(enrollment_integration_attempts_total[5m]))", "{{result}}")], 16, 21, 8, 8,
       draw="bars", stack=True,
       overrides=[color_by_name("SUCCESS", "green"), color_by_name("RETRYING", "orange"),
                  color_by_name("FAILURE", "red")])

# ---- data quality and security
row("Data quality and security", 29)
panels.append({"id": pid(), "type": "bargauge", "title": "Data-quality findings (latest load)", "datasource": DS,
               "gridPos": {"h": 11, "w": 12, "x": 0, "y": 30},
               "targets": [target("sort_desc(enrollment_data_quality_findings)", "{{rule}} · {{action}}",
                                  instant=True)],
               "fieldConfig": {"defaults": {"unit": "none", "color": {"mode": "fixed", "fixedColor": "blue"},
                                            "thresholds": thresholds(("blue", None))}, "overrides": []},
               "options": {"orientation": "horizontal", "displayMode": "basic", "showUnfilled": True,
                           "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                           "minVizHeight": 10, "maxVizHeight": 18, "valueMode": "text", "namePlacement": "left"}})
series("Sign-in activity",
       [target("enrollment_auth_failed_logins_24h", "failed sign-ins (24 h)", ref="A"),
        target("enrollment_auth_locked_accounts", "locked accounts", ref="B"),
        target("enrollment_auth_active_sessions", "active sessions", ref="C"),
        target("enrollment_auth_active_api_keys", "active API keys", ref="D")],
       12, 30, 12, 11,
       overrides=[color_by_name("failed sign-ins (24 h)", "orange"), color_by_name("locked accounts", "red"),
                  color_by_name("active sessions", "blue"), color_by_name("active API keys", "purple")])

# ---- LMS sync (inbound integration)
row("LMS activity sync", 41)
def stat_at(title, expr, x, y, w, **kw):
    stat(title, expr, x, w, **kw)
    panels[-1]["gridPos"]["y"] = y
stat_at("Since last LMS sync", "time() - enrollment_lms_sync_last_success_timestamp_seconds", 0, 42, 4, unit="s",
        th=thresholds(("green", None), ("orange", 300), ("red", 600)),
        desc="Time since the last successful page fetch from the LMS (runs every 30 s when caught up)")
stat_at("LMS fetches failing", "enrollment_lms_sync_consecutive_failures", 4, 42, 4,
        th=thresholds(("green", None), ("orange", 1), ("red", 5)), desc="Page fetches failed in a row")
stat_at("Rejected (1 h)", 'sum(increase(enrollment_lms_events_total{outcome="rejected"}[1h]))', 0, 46, 8,
        th=thresholds(("green", None), ("orange", 10)), decimals=0,
        desc="LMS events that could not be mapped or validated; see the Integrations page for reasons")
series("LMS events per 5 minutes",
       [target('sum by (outcome) (increase(enrollment_lms_events_total[5m]))', "{{outcome}}")],
       8, 42, 16, 8, overrides=[color_by_name("stored", "green"), color_by_name("rejected", "red")])

# ---- landing zone and assistant
row("Landing zone and assistant", 50)
stat_at("Uploads failed (24 h)", 'sum(enrollment_ingestions_24h{status=~"failed|invalid"})', 0, 51, 4,
        th=thresholds(("green", None), ("red", 1)), desc="Workbooks from the landing zone that could not be loaded")
stat_at("Oldest file waiting", "enrollment_ingest_oldest_waiting_age_seconds", 4, 51, 4, unit="s",
        th=thresholds(("green", None), ("orange", 300), ("red", 900)), desc="0 when nothing is waiting to load")
series("Landing-zone files (24 h) by outcome", [target("enrollment_ingestions_24h", "{{status}}")], 8, 51, 8, 8,
       overrides=[color_by_name("succeeded", "green"), color_by_name("failed", "red"), color_by_name("invalid", "red"),
                  color_by_name("duplicate", "blue"), color_by_name("queued", "orange")])
series("Assistant (24 h)", [target("enrollment_assistant_requests_24h", "{{status}}", ref="A"),
                            target("enrollment_assistant_tokens_24h / 1000", "tokens (thousands)", ref="B")],
       16, 51, 8, 8, desc="Questions and summaries answered and failed; LLM tokens used",
       overrides=[color_by_name("answered", "green"), color_by_name("failed", "red")])
stat_at("Assistant tokens (24 h)", "enrollment_assistant_tokens_24h", 0, 55, 8, decimals=0,
        th=thresholds(("blue", None)), desc="Prompt plus completion tokens of the LLM")

dashboard = {
    "uid": "enrollment-overview", "title": "Enrollment Insights · Operations",
    "description": "API traffic, data pipeline, SIS delivery, LMS sync, forecast and sign-in health. "
                   "Source: /metrics on the API.",
    "tags": ["enrollment"], "timezone": "browser", "editable": False, "graphTooltip": 1,
    "time": {"from": "now-3h", "to": "now"}, "refresh": "30s", "schemaVersion": 39, "version": 1,
    "links": [{"title": "App", "type": "link", "url": "http://localhost:8080", "targetBlank": True},
              {"title": "Prometheus alerts", "type": "link", "url": "http://localhost:9090/alerts",
               "targetBlank": True}],
    "templating": {"list": []}, "annotations": {"list": []}, "panels": panels,
}


def render() -> str:
    return json.dumps(dashboard, indent=2) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate the Grafana dashboard JSON")
    parser.add_argument("--check", action="store_true", help="exit 1 if the JSON file differs from this script")
    parser.add_argument("--stdout", action="store_true", help="print the JSON instead of writing the file")
    parser.add_argument("--out", type=pathlib.Path, default=OUT)
    args = parser.parse_args(argv)
    text = render()
    if args.stdout:
        sys.stdout.write(text)
    elif args.check:
        if not args.out.exists() or args.out.read_text(encoding="utf-8") != text:
            print(f"{args.out} is out of date: run `make dashboard` and commit it.", file=sys.stderr)
            return 1
        print(f"{args.out} is up to date ({len(panels)} panels).")
    else:
        args.out.write_text(text, encoding="utf-8")
        print(f"{len(panels)} panels written to {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
