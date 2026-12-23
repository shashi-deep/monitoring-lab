"""Generate synthetic traces, send them as OTLP/HTTP JSON, and read the collector's output."""

from __future__ import annotations

import json
import random
import time
import urllib.request
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

OK, ERROR = 1, 2  # OTLP status codes
SPANS_PER_TRACE = 3
ID_BITS = (128, 64, 64, 64)  # one trace id, three span ids
GROUPS = {
    "normal": 4500,
    "error": 100,  # the payment span fails; the root span still says OK
    "slow": 100,  # the root span takes longer than one second
    "late error": 100,  # as "error", but the failing span is exported seconds later
}


@dataclass(frozen=True)
class Span:
    trace: str
    id: str
    parent: str
    service: str
    name: str
    start_ns: int
    end_ns: int
    status: int

    def otlp(self) -> dict:
        return {
            "traceId": self.trace,
            "spanId": self.id,
            "parentSpanId": self.parent,
            "name": self.name,
            "kind": 2,
            "startTimeUnixNano": str(self.start_ns),
            "endTimeUnixNano": str(self.end_ns),
            "status": {"code": self.status},
        }


def make_trace(group: str, rng: random.Random, start_ns: int) -> list[Span]:
    """Root in `shop`, one child in `stock`, one child in `payment` (last in the list)."""
    trace, root, stock, payment = (f"{rng.getrandbits(bits):0{bits // 4}x}" for bits in ID_BITS)
    total_ms = rng.uniform(1200, 3000) if group == "slow" else rng.uniform(20, 400)
    failed = ERROR if "error" in group else OK

    def span(id_: str, parent: str, service: str, name: str, start: float, end: float, status: int):
        times = (start_ns + int(total_ms * share * 1e6) for share in (start, end))
        return Span(trace, id_, parent, service, name, *times, status)

    return [
        span(root, "", "shop", "POST /checkout", 0, 1, OK),
        span(stock, root, "stock", "reserve", 0.1, 0.3, OK),
        span(payment, root, "payment", "charge", 0.35, 0.9, failed),
    ]


def generate(seed: int = 1) -> dict[str, list[list[Span]]]:
    rng = random.Random(seed)
    now = time.time_ns()
    return {
        group: [make_trace(group, rng, now) for _ in range(count)]
        for group, count in GROUPS.items()
    }


def payload(spans: Iterable[Span]) -> bytes:
    by_service = defaultdict(list)
    for span in spans:
        by_service[span.service].append(span.otlp())
    resources = [
        {
            "resource": {
                "attributes": [{"key": "service.name", "value": {"stringValue": service}}]
            },
            "scopeSpans": [{"spans": items}],
        }
        for service, items in by_service.items()
    ]
    return json.dumps({"resourceSpans": resources}).encode()


def send(spans: Iterable[Span], endpoint: str) -> None:
    request = urllib.request.Request(
        f"{endpoint}/v1/traces", payload(spans), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        rejected = json.load(response).get("partialSuccess", {}).get("rejectedSpans", 0)
    if int(rejected):
        raise RuntimeError(f"the collector rejected {rejected} spans")


def read_output(path: Path) -> dict[str, set[str]]:
    """Return {trace id: span ids} from a file written by the collector's file exporter."""
    kept: dict[str, set[str]] = defaultdict(set)
    for line in path.read_text("utf-8").splitlines():
        for resource in json.loads(line)["resourceSpans"]:
            for scope in resource["scopeSpans"]:
                for span in scope["spans"]:
                    kept[span["traceId"]].add(span["spanId"])
    return kept
