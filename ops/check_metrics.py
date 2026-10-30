"""Check that every metric the alert rules and the dashboard use is one the API actually exports.

    python3 ops/check_metrics.py          # from the repository root; exit 1 on a mismatch (CI, make lint)

A renamed or removed metric doesn't break Prometheus or Grafana loudly: an alert just never fires
and a panel shows "No data". This catches that before it ships. Standard library only.

Defined metrics are the quoted metric names in backend/app/metrics.py. A used name matches a
defined one directly or with the suffixes Prometheus adds: _total and _created for counters;
_bucket, _count and _sum for histograms.
"""

import argparse
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PREFIX = "enrollment_"
# Every quoted "enrollment_…" string in metrics.py is a metric name: they are declared directly
# (Counter(...), GaugeMetricFamily(...)) or in tables the collector loops over.
DEFINED = re.compile(r"""["'](enrollment_[a-z0-9_]+)["']""")
USED = re.compile(r"\b(enrollment_[a-z0-9_]+)\b")
SUFFIXES = ("_total", "_created", "_bucket", "_count", "_sum")


def defined_metrics(metrics_py: pathlib.Path) -> set[str]:
    return set(DEFINED.findall(metrics_py.read_text(encoding="utf-8")))


def used_in_alerts(alerts_yml: pathlib.Path) -> dict[str, set[str]]:
    """{metric: {alert names}}, from each rule's expr (YAML parsed line by line: no PyYAML needed)."""
    used: dict[str, set[str]] = {}
    alert, in_expr = "?", False
    for line in alerts_yml.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if m := re.match(r"-\s*alert:\s*(\S+)", stripped):
            alert, in_expr = m.group(1), False
        elif stripped.startswith("expr:"):
            in_expr = True
            stripped = stripped[len("expr:"):]
        elif re.match(r"(for|labels|annotations|summary|runbook|severity):", stripped):
            in_expr = False
        if in_expr:
            for name in USED.findall(stripped):
                used.setdefault(name, set()).add(alert)
    return used


def used_in_dashboard(dashboard_json: pathlib.Path) -> dict[str, set[str]]:
    """{metric: {panel titles}}, from every query target."""
    used: dict[str, set[str]] = {}
    for panel in json.loads(dashboard_json.read_text(encoding="utf-8"))["panels"]:
        for target in panel.get("targets", []):
            for name in USED.findall(target.get("expr", "")):
                used.setdefault(name, set()).add(panel.get("title", "?"))
    return used


def resolves(name: str, defined: set[str]) -> bool:
    return name in defined or any(name.endswith(s) and name[: -len(s)] in defined for s in SUFFIXES)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--metrics", type=pathlib.Path, default=ROOT / "backend" / "app" / "metrics.py")
    parser.add_argument("--ops", type=pathlib.Path, default=ROOT / "ops")
    args = parser.parse_args(argv)

    defined = defined_metrics(args.metrics)
    if not defined:
        print(f"no metrics found in {args.metrics}", file=sys.stderr)
        return 1
    sources = {
        "alert": used_in_alerts(args.ops / "prometheus" / "alerts.yml"),
        "panel": used_in_dashboard(args.ops / "grafana" / "dashboards" / "enrollment.json"),
    }
    problems = [f"  {name}: used by {kind} {', '.join(sorted(where))}"
                for kind, used in sources.items() for name, where in sorted(used.items())
                if not resolves(name, defined)]
    used_all = {n for used in sources.values() for n in used}
    unused = sorted(d for d in defined if not any(n == d or resolves(n, {d}) for n in used_all))

    if problems:
        print("Metrics used but not exported by the API:", *problems, sep="\n", file=sys.stderr)
        return 1
    alerts = {a for where in sources["alert"].values() for a in where}
    panels = {t for where in sources["panel"].values() for t in where}
    print(f"OK: {len(used_all)} metric names used by {len(alerts)} alerts and {len(panels)} panels, "
          f"all exported by the API ({len(defined)} metrics).")
    if unused:
        print("Exported but not used by any alert or panel (fine, but worth a look):", ", ".join(unused))
    return 0


if __name__ == "__main__":
    sys.exit(main())
