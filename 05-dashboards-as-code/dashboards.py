"""Build Grafana dashboards from Python.

    python dashboards.py OUT_DIR      write one JSON file per dashboard

The output is Grafana's classic JSON model, the `spec` of the dashboard API's v1 schema.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Iterable
from pathlib import Path

Json = dict
PROMETHEUS = {"type": "prometheus", "uid": "prometheus"}
WIDTH, HEIGHT, COLUMNS = 12, 8, 24


def panel(title: str, unit: str, queries: dict[str, str], description: str) -> Json:
    """A time series panel. `queries` maps each legend to its PromQL."""
    return {
        "type": "timeseries",
        "title": title,
        "description": description,
        "datasource": PROMETHEUS,
        "fieldConfig": {"defaults": {"unit": unit, "min": 0}, "overrides": []},
        "options": {"legend": {"displayMode": "list", "placement": "bottom"}},
        "targets": [
            {
                "refId": chr(ord("A") + index),
                "datasource": PROMETHEUS,
                "expr": expr,
                "legendFormat": legend,
            }
            for index, (legend, expr) in enumerate(queries.items())
        ],
    }


def variable(name: str, metric: str) -> Json:
    """A drop-down with the values of one label. The label has the same name as the variable."""
    query = f"label_values({metric}, {name})"
    return {
        "name": name,
        "type": "query",
        "datasource": PROMETHEUS,
        "query": {"query": query, "refId": name},
        "definition": query,
        "refresh": 2,
        "includeAll": True,
        "allValue": ".*",
        "multi": True,
        "current": {"text": "All", "value": "$__all"},
    }


def dashboard(uid: str, title: str, variables: Iterable[Json], panels: Iterable[Json]) -> Json:
    """Place panels left to right, two per row, and number them."""
    placed = []
    for index, item in enumerate(panels):
        x = index * WIDTH % COLUMNS
        y = index * WIDTH // COLUMNS * HEIGHT
        position = {"x": x, "y": y, "w": WIDTH, "h": HEIGHT}
        placed.append({"id": index + 1, "gridPos": position, **item})
    return {
        "uid": uid,
        "title": title,
        "tags": ["generated"],
        "editable": False,
        "schemaVersion": 41,
        "refresh": "30s",
        "time": {"from": "now-1h", "to": "now"},
        "templating": {"list": list(variables)},
        "panels": placed,
    }


def shop_service() -> Json:
    picked = 'route=~"$route"'
    requests = f"http_requests_total{{{picked}}}"
    errors = f'http_requests_total{{{picked}, status=~"5.."}}'
    buckets = f"http_request_duration_seconds_bucket{{{picked}}}"

    def rate(selector: str, by: str = "route") -> str:
        return f"sum by ({by}) (rate({selector}[$__rate_interval]))"

    return dashboard(
        "shop-service",
        "Shop: service health",
        [variable("route", "http_requests_total")],
        [
            panel("Requests", "reqps", {"{{route}}": rate(requests)}, "Requests per second."),
            panel(
                "Errors",
                "percentunit",
                {"{{route}}": f"{rate(errors)} / {rate(requests)}"},
                "Share of requests that returned a 5xx status.",
            ),
            panel(
                "Latency",
                "s",
                {f"p{q}": f"histogram_quantile(0.{q}, {rate(buckets, by='le')})" for q in (50, 95)},
                "Estimated from histogram buckets, over the selected routes together.",
            ),
            panel(
                "Jobs waiting",
                "short",
                {"{{queue}}": "sum by (queue) (job_queue_depth)"},
                "Queue depth. It should return to zero.",
            ),
        ],
    )


DASHBOARDS = [shop_service()]


def main(out: str) -> None:
    folder = Path(out)
    folder.mkdir(parents=True, exist_ok=True)
    for item in DASHBOARDS:
        path = folder / f"{item['uid']}.json"
        path.write_text(json.dumps(item, indent=2) + "\n", "utf-8", newline="\n")
        print(path)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
