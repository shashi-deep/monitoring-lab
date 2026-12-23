"""The synthetic service the dashboards are about. Its /metrics page is the source of truth."""

from __future__ import annotations

import random
import sys
import threading
import time

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, start_http_server

ROUTES = {"/cart": 0.08, "/checkout": 0.35, "/search": 0.15}  # mean seconds


class Shop:
    def __init__(self, seed: int = 1) -> None:
        self.registry = CollectorRegistry()
        self.rng = random.Random(seed)
        self.requests = Counter(
            "http_requests", "Requests served", ["route", "status"], registry=self.registry
        )
        self.seconds = Histogram(
            "http_request_duration_seconds",
            "Request time",
            ["route"],
            buckets=(0.05, 0.1, 0.25, 0.5, 1, 2.5),
            registry=self.registry,
        )
        self.queue = Gauge("job_queue_depth", "Jobs waiting", ["queue"], registry=self.registry)
        for route in ROUTES:  # create every series at 0, so rate() sees the first error
            for status in ("200", "500"):
                self.requests.labels(route, status)

    def serve_one(self) -> None:
        route = self.rng.choice(list(ROUTES))
        status = "500" if self.rng.random() < 0.03 else "200"
        self.requests.labels(route, status).inc()
        self.seconds.labels(route).observe(self.rng.expovariate(1 / ROUTES[route]))
        self.queue.labels("mail").set(self.rng.randrange(20))


def run(port: int) -> None:
    """Expose /metrics and make traffic in the background."""
    shop = Shop()
    start_http_server(port, addr="127.0.0.1", registry=shop.registry)

    def traffic() -> None:
        while True:
            shop.serve_one()
            time.sleep(0.01)

    threading.Thread(target=traffic, daemon=True).start()


if __name__ == "__main__":
    run(int(sys.argv[1]) if len(sys.argv) > 1 else 8000)
    threading.Event().wait()
