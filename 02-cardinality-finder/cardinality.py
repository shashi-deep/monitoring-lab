"""Find the metrics and labels that create the most time series.

    python cardinality.py FILE_OR_URL                     read one /metrics page
    python cardinality.py FILE_OR_URL --before OLD_FILE   also show what grew since OLD_FILE
    python cardinality.py --prometheus http://localhost:9090

For every label it counts how many series would be left if that label were aggregated away.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
import urllib.request
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

from prometheus_client.parser import text_string_to_metric_families

Labels = dict[str, str]
STRUCTURAL = {"le", "quantile"}  # removing these breaks the histogram or summary
PAIR_CANDIDATES = 8  # check pairs among the labels with the most values


@dataclass
class Saving:
    labels: tuple[str, ...]
    saved: int
    values: int  # distinct values of the label, or of the pair
    example: str


def read_text(source: str) -> str:
    if source.startswith(("http://", "https://")):
        with urllib.request.urlopen(source, timeout=10) as response:
            return response.read().decode("utf-8")
    return Path(source).read_text("utf-8")


def parse(text: str) -> dict[str, list[Labels]]:
    """Return every series on a /metrics page, grouped by the name Prometheus stores."""
    metrics = defaultdict(list)
    for family in text_string_to_metric_families(text):
        for sample in family.samples:
            metrics[sample.name].append(sample.labels)
    return dict(metrics)


def series_without(series: Iterable[Labels], dropped: tuple[str, ...]) -> int:
    return len({frozenset((k, v) for k, v in s.items() if k not in dropped) for s in series})


def saving(series: list[Labels], dropped: tuple[str, ...]) -> Saving:
    values = {tuple(s.get(label, "") for label in dropped) for s in series}
    example = max(sorted(value[0] for value in values), key=len)
    return Saving(dropped, len(series) - series_without(series, dropped), len(values), example)


def savings(series: list[Labels]) -> list[Saving]:
    """What dropping each label saves, plus pairs of labels that only save when dropped together.

    `pod` and `instance` often change together. Dropping either one alone saves nothing.
    """
    names = {label for s in series for label in s} - STRUCTURAL
    single = {name: saving(series, (name,)) for name in names}
    found = [s for s in single.values() if s.saved]
    widest = sorted(names, key=lambda name: (-single[name].values, name))[:PAIR_CANDIDATES]
    for a, b in combinations(sorted(widest), 2):
        pair = saving(series, (a, b))
        if pair.saved and not single[a].saved and not single[b].saved:
            found.append(pair)
    return sorted(found, key=lambda s: (-s.saved, s.labels))


def growth(before: dict[str, list[Labels]], after: dict[str, list[Labels]]) -> list[str]:
    """One line per metric that gained series, naming the label with the most new values."""
    rows = []
    for metric, series in after.items():
        old = before.get(metric, [])
        gained = len(series) - len(old)
        if gained <= 0:
            continue
        new_values = {}
        for label in {label for s in series for label in s}:
            seen = {s.get(label) for s in old}
            new_values[label] = len({s.get(label) for s in series} - seen)
        blame = max(sorted(new_values), key=new_values.get, default=None)
        why = f"new metric, {gained} series"
        if old:
            why = f"{len(old)} -> {len(series)}"
        if blame and new_values[blame]:
            why += f", {new_values[blame]} new values of {blame!r}"
        rows.append((gained, f"  +{gained:<7} {metric:<44} {why}"))
    return [line for _, line in sorted(rows, key=lambda row: (-row[0], row[1]))]


def report(metrics: dict[str, list[Labels]], total: int, top: int) -> list[str]:
    lines = []
    for metric in sorted(metrics, key=lambda name: (-len(metrics[name]), name))[:top]:
        series = metrics[metric]
        lines.append(f"{metric}  {len(series)} series, {len(series) / total:.0%} of the total")
        for item in savings(series)[:4]:
            share = item.saved / len(series)
            text = f"drop {' + '.join(item.labels)}"
            lines.append(
                f"    {text:<28} saves {item.saved:>6} ({share:>4.0%})"
                f"   {item.values} values, such as {item.example[:40]!r}"
            )
    return lines


class Prometheus:
    def __init__(self, url: str) -> None:
        self.url = url.rstrip("/")

    def get(self, path: str, **params: str | int) -> dict | list:
        url = f"{self.url}/api/v1/{path}?{urllib.parse.urlencode(params)}"
        with urllib.request.urlopen(url, timeout=30) as response:
            return json.load(response)["data"]

    def status(self, top: int) -> tuple[int, dict[str, int]]:
        """Series in the TSDB head: the total, and the largest metrics."""
        data = self.get("status/tsdb", limit=top)
        largest = {row["name"]: row["value"] for row in data["seriesCountByMetricName"]}
        return data["headStats"]["numSeries"], largest

    def active_total(self) -> int:
        """How many series are still being scraped, over all metrics."""
        result = self.get("query", query='count({__name__=~".+"})')["result"]
        return int(result[0]["value"][1]) if result else 0

    def active(self, metric: str) -> list[Labels]:
        """The series of one metric that are still being scraped."""
        query = f"{{__name__={json.dumps(metric)}}}"
        result = self.get("query", query=query)["result"]
        return [{k: v for k, v in row["metric"].items() if k != "__name__"} for row in result]


def scan_prometheus(url: str, top: int) -> list[str]:
    server = Prometheus(url)
    total, largest = server.status(top)
    lines = [f"{total} series in the TSDB head", ""]
    lines.append(f"{'metric':<44} {'in head':>8} {'active':>8}   no longer scraped")
    metrics = {}
    for metric, in_head in largest.items():
        metrics[metric] = server.active(metric)
        active = len(metrics[metric])
        lines.append(f"{metric:<44} {in_head:>8} {active:>8}   {in_head - active}")
    scraped = {metric: series for metric, series in metrics.items() if series}
    return [*lines, "", *report(scraped, server.active_total(), top)]


def scan_page(source: str, before: str | None, top: int) -> list[str]:
    metrics = parse(read_text(source))
    total = sum(map(len, metrics.values()))
    lines = [f"{total} series in {len(metrics)} metrics", ""]
    if before:
        old = parse(read_text(before))
        old_total = sum(map(len, old.values()))
        lines += [f"Growth since {before}: {total - old_total:+d} series"]
        lines += [*growth(old, metrics)[:top], ""]
    return lines + report(metrics, total, top)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("source", nargs="?", help="a /metrics URL or a saved copy")
    parser.add_argument("--before", help="an older copy of the same page")
    parser.add_argument("--prometheus", help="ask a Prometheus server instead")
    parser.add_argument("--top", type=int, default=5, help="metrics to show (default 5)")
    args = parser.parse_args(argv)
    if bool(args.source) == bool(args.prometheus):
        parser.error("give either a /metrics source or --prometheus")
    if args.prometheus:
        lines = scan_prometheus(args.prometheus, args.top)
    else:
        lines = scan_page(args.source, args.before, args.top)
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
