"""Synthetic logs with a known template for every line. All names and values are invented."""

from __future__ import annotations

import random
import uuid
from collections.abc import Callable

Line = tuple[str, str]  # (the template it came from, the log line)

NAMES = ["asha", "ben", "carmen", "dmitri", "elif", "farid", "grace", "hugo"]
ITEMS = ["lamp", "desk", "chair", "mug", "poster", "clock"]

FIELDS: dict[str, Callable[[random.Random], str]] = {
    "ip": lambda r: f"10.{r.randrange(9)}.{r.randrange(250)}.{r.randrange(1, 250)}",
    "port": lambda r: str(r.randrange(1024, 65000)),
    "num": lambda r: str(r.randrange(1, 90000)),
    "ms": lambda r: f"{r.randrange(1, 4000)}ms",
    "pct": lambda r: f"{r.randrange(1, 100)}%",
    "uuid": lambda r: str(uuid.UUID(int=r.getrandbits(128), version=4)),
    "sha": lambda r: f"{r.getrandbits(48):012x}",
    "user": lambda r: r.choice(NAMES),
    "item": lambda r: r.choice(ITEMS),
    "items": lambda r: " ".join(r.sample(ITEMS, r.randrange(1, 5))),
    "path": lambda r: r.choice(["/", "/cart", "/search", f"/users/{r.randrange(900)}"]),
    "verb": lambda r: r.choice(["GET", "POST", "PUT"]),
    "host": lambda r: f"node-{r.choice('abcdefgh')}{r.randrange(10)}",
    "table": lambda r: r.choice(["orders", "users", "events", "stock"]),
    "topic": lambda r: r.choice(["mail", "billing", "audit"]),
}

SHOP = [
    "Served {verb} {path} in {ms}",
    "Served {verb} {path} from cache",
    "Payment accepted for order {num}",
    "Payment rejected for order {num}",
    "User {user} logged in from {ip}",
    "User {user} logged out",
    "{user} added {item} to cart {uuid}",
    "{user} removed {item} from cart {uuid}",
    "Order {num} shipped to {user}",
    "Cart {uuid} expired after {num} minutes",
    "Cache hit ratio {pct}",
    "Reserved stock for items {items}",
    "Sending receipt {uuid} to {user}",
    "Retrying gateway call, attempt {num} of 5",
    "Gateway timeout after {ms}",
    "Search for {item} returned {num} results",
    "Session {sha} created",
    "Session {sha} closed",
    "Config reloaded",
    "Feature flags refreshed from {ip}:{port}",
]

PLATFORM = [
    "Accepted connection from {ip}:{port}",
    "Closed connection from {ip}:{port}",
    "Node {host} joined the cluster",
    "Node {host} left the cluster",
    "Checkpoint {num} complete, wrote {num} buffers in {ms}",
    "Checkpoint {num} starting",
    "Vacuum of table {table} removed {num} rows",
    "Slow query on {table} took {ms}",
    "Replica {host} is {ms} behind",
    "Replica {host} is in sync",
    "Leader election started by {host}",
    "{host} became leader for term {num}",
    "{host} disk usage at {pct}",
    "Compacted segments {items}",
    "Consumer group {topic} lag is {num}",
    "Consumer group {topic} rebalanced",
    "Snapshot {sha} uploaded in {ms}",
    "Snapshot {sha} failed checksum",
    "Certificate for {host} expires in {num} days",
    "Garbage collection paused for {ms}",
]

LOGS = {"shop": SHOP, "platform": PLATFORM}


def fill(template: str, rng: random.Random) -> str:
    message = template
    for name, make in FIELDS.items():
        while f"{{{name}}}" in message:
            message = message.replace(f"{{{name}}}", make(rng), 1)
    return message


def generate(templates: list[str], count: int, seed: int, weights: dict[str, float] | None = None):
    """Write `count` labelled lines. Earlier templates are more common, as in most real logs."""
    rng = random.Random(seed)
    default = {template: 1 / (rank + 1) for rank, template in enumerate(templates)}
    odds = {**default, **(weights or {})}
    picked = rng.choices(list(odds), weights=list(odds.values()), k=count)
    lines: list[Line] = []
    for second, template in enumerate(picked):
        stamp = f"2026-01-05T{second // 3600 % 24:02}:{second // 60 % 60:02}:{second % 60:02}Z"
        lines.append((template, f"{stamp} INFO {fill(template, rng)}"))
    return lines
