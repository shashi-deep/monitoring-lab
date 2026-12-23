"""A synthetic web shop's /metrics page, before and after a deploy that adds a bad label.

Before: `route` is the template, such as /users/{id}.
After:  someone puts the raw path in `route`, so every user becomes a new label value.
"""

from __future__ import annotations

import random

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest

PODS = ["shop-7d9f-a", "shop-7d9f-b", "shop-7d9f-c"]
ROUTES = {"/": "GET", "/cart": "POST", "/users/{id}": "GET"}
STATUSES = ["200", "200", "200", "404", "500"]


def page(raw_paths: bool, users: int = 200, requests: int = 6000, drop: tuple[str, ...] = ()):
    """Render the page. `drop` removes labels from the code, to check the finder's estimates."""
    registry = CollectorRegistry()

    def labels(*names: str) -> list[str]:
        return [name for name in names if name not in drop]

    def pick(**values: str) -> dict[str, str]:
        return {name: value for name, value in values.items() if name not in drop}

    counted = labels("method", "route", "status", "pod", "node")
    timed = labels("method", "route", "pod", "node")
    hits = Counter("http_requests", "Requests served", counted, registry=registry)
    seconds = Histogram(
        "http_request_duration_seconds",
        "Request time",
        timed,
        buckets=(0.05, 0.1, 0.25, 0.5, 1, 2.5),
        registry=registry,
    )
    pooled = labels("pool", "pod", "node")
    pool = Gauge("db_pool_connections", "Open connections", pooled, registry=registry)

    rng = random.Random(7)
    for number, pod in enumerate(PODS):
        pool.labels(**pick(pool="main", pod=pod, node=f"node-{number}")).set(10)
    for _ in range(requests):
        number = rng.randrange(len(PODS))
        where = {"pod": PODS[number], "node": f"node-{number}"}
        route = rng.choice(list(ROUTES))
        method = ROUTES[route]
        if raw_paths:
            route = route.replace("{id}", str(1000 + rng.randrange(users)))
        status = rng.choice(STATUSES)
        hits.labels(**pick(method=method, route=route, status=status, **where)).inc()
        seconds.labels(**pick(method=method, route=route, **where)).observe(rng.expovariate(8))
    return generate_latest(registry).decode()
