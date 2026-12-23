"""Check every query in a dashboard against the metrics a service really exposes."""

from __future__ import annotations

import re
from collections.abc import Iterator

import promql_parser as promql
from prometheus_client import generate_latest
from prometheus_client.parser import text_string_to_metric_families
from prometheus_client.registry import Collector, CollectorRegistry

Catalog = dict[str, set[str]]  # metric name -> its label names
ADDED_BY_PROMETHEUS = {"job", "instance"}
DURATIONS = re.compile(
    r"\$__(rate_interval|interval|range)\b|\$\{__(rate_interval|interval|range)\}"
)
LABEL_VALUES = re.compile(r"label_values\((\w+), (\w+)\)")
VARIABLE = re.compile(r"\$\{(\w+)(?::\w+)?\}|\$(\w+)")


def catalog(registry: CollectorRegistry | Collector) -> Catalog:
    """List the series names and labels on a service's /metrics page."""
    found: Catalog = {"up": set(ADDED_BY_PROMETHEUS)}
    for family in text_string_to_metric_families(generate_latest(registry).decode()):
        for sample in family.samples:
            found.setdefault(sample.name, set(ADDED_BY_PROMETHEUS)).update(sample.labels)
    return found


def queries(dashboard: dict) -> Iterator[tuple[str, str]]:
    for panel in dashboard["panels"]:
        for target in panel.get("targets", []):
            yield f"{panel['title']} ({target['refId']})", target["expr"]


def check_dashboard(dashboard: dict, known: Catalog) -> list[str]:
    variables = {item["name"] for item in dashboard["templating"]["list"]}
    problems = []
    for item in dashboard["templating"]["list"]:
        found = LABEL_VALUES.fullmatch(item["query"]["query"])
        if not found:
            problems.append(
                f"variable ${item['name']}: only label_values(metric, label) is checked"
            )
            continue
        metric, label = found.groups()
        if label not in known.get(metric, ()):
            problems.append(f"variable ${item['name']}: no {metric} series has label {label!r}")
    for where, expr in queries(dashboard):
        problems += [f"{where}: {problem}" for problem in check_query(expr, known, variables)]
    return problems


def check_query(expr: str, known: Catalog, variables: set[str]) -> list[str]:
    plain = DURATIONS.sub("5m", expr)  # Grafana fills these in before Prometheus sees them
    problems = [
        f"variable ${name} is not defined"
        for name in dict.fromkeys(a or b for a, b in VARIABLE.findall(plain))
        if name not in variables
    ]
    try:
        tree = promql.parse(VARIABLE.sub("x", plain))
    except ValueError as error:
        return [*problems, f"does not parse: {error}"]
    problems += [problem for node in walk(tree) for problem in check_node(node, known)]
    return list(dict.fromkeys(problems))


def walk(tree: promql.Expr) -> list[promql.Expr]:
    nodes: list[promql.Expr] = []
    promql.walk(tree, lambda node: nodes.append(node))
    return nodes


def selectors(tree: promql.Expr) -> list[promql.VectorSelector]:
    return [node for node in walk(tree) if isinstance(node, promql.VectorSelector)]


def check_node(node: promql.Expr, known: Catalog) -> Iterator[str]:
    if isinstance(node, promql.VectorSelector):
        if node.name is None:
            yield "a selector without a metric name cannot be checked"
            return
        if node.name not in known:
            yield f"no metric named {node.name}"
            return
        for matcher in node.matchers.matchers:
            if matcher.name not in known[node.name]:
                yield f"{node.name} has no label {matcher.name!r}"

    if isinstance(node, promql.AggregateExpr):
        inside = [known[s.name] for s in selectors(node.expr) if s.name in known]
        for label in grouped_by(node) or []:
            if inside and not any(label in labels for labels in inside):
                yield f"groups by {label!r}, which no metric in the query has"

    if isinstance(node, promql.Call) and node.func.name == "histogram_quantile":
        inner = node.args[1]
        if isinstance(inner, promql.AggregateExpr) and drops(inner, "le"):
            yield "histogram_quantile needs the 'le' label, but the aggregation drops it"


def grouped_by(node: promql.AggregateExpr) -> list[str] | None:
    """The labels in `by (...)`, or None for `without (...)`."""
    if node.modifier is None:
        return []
    return node.modifier.labels if node.modifier.type == promql.AggModifierType.By else None


def drops(node: promql.AggregateExpr, label: str) -> bool:
    kept = grouped_by(node)
    return label in node.modifier.labels if kept is None else label not in kept
