"""Send the same traces through tail and head sampling in a real Collector, and count what is left.

    python run.py                 both runs, with decision_wait shorter and longer than the delay
    python run.py --wait 8        one run

Needs the Collector in ./bin: tools/fetch.sh otelcol (Linux).
"""

from __future__ import annotations

import argparse
import contextlib
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import traces

HERE = Path(__file__).parent
BINARY = HERE.parent / "bin" / "otelcol" / "otelcol-contrib"
ENDPOINT = "http://127.0.0.1:4318"
LATE_BY = 4  # seconds between a trace's first spans and its late span
BATCH = 250  # traces per request


@dataclass
class Count:
    sent: int
    complete: int  # traces with all their spans
    partial: int  # traces that lost some of their spans


@contextlib.contextmanager
def collector(wait: int, out: Path) -> Iterator[None]:
    env = {**os.environ, "DECISION_WAIT": f"{wait}s", "OUT_DIR": str(out)}
    with open(out / "collector.log", "w") as log:
        command = [str(BINARY), "--config", str(HERE / "collector.yaml")]
        process = subprocess.Popen(command, env=env, stdout=log, stderr=log)
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                traces.send([], ENDPOINT)
                break
            except (urllib.error.URLError, ConnectionError):
                if process.poll() is not None or time.monotonic() > deadline:
                    log_text = (out / "collector.log").read_text()
                    raise RuntimeError(f"the collector did not start:\n{log_text}") from None
                time.sleep(0.2)
        yield
    finally:
        process.terminate()  # the processor decides on whatever it still holds
        process.wait(30)


def send_all(groups: dict[str, list[list[traces.Span]]]) -> None:
    """Send child spans before their root, in separate requests, as separate services would."""
    everything = [trace for group in groups.values() for trace in group]
    late = {trace[0].trace for trace in groups["late error"]}
    delayed = []
    for start in range(0, len(everything), BATCH):
        batch = everything[start : start + BATCH]
        delayed += [trace[2] for trace in batch if trace[0].trace in late]
        children = [trace[1] for trace in batch]
        children += [trace[2] for trace in batch if trace[0].trace not in late]
        traces.send(children, ENDPOINT)
        traces.send([trace[0] for trace in batch], ENDPOINT)
    time.sleep(LATE_BY)
    traces.send(delayed, ENDPOINT)


def count(groups: dict, kept: dict[str, set[str]]) -> dict[str, Count]:
    result = {}
    for name, group in groups.items():
        sizes = [len(kept.get(trace[0].trace, ())) for trace in group]
        complete = sizes.count(traces.SPANS_PER_TRACE)
        partial = sum(0 < size < traces.SPANS_PER_TRACE for size in sizes)
        result[name] = Count(len(group), complete, partial)
    return result


def run(wait: int) -> tuple[dict[str, Count], dict[str, Count]]:
    groups = traces.generate()
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        with collector(wait, out):
            send_all(groups)
            time.sleep(wait + 2)
        kept = [traces.read_output(out / f"{name}.jsonl") for name in ("tail", "head")]
    return count(groups, kept[0]), count(groups, kept[1])


def show(wait: int, tail: dict[str, Count], head: dict[str, Count]) -> None:
    print(f"decision_wait {wait}s, late spans arrive after {LATE_BY}s")
    print(f"  {'traces':<12}{'sent':>6}{'tail: complete':>17}{'partial':>9}", end="")
    print(f"{'head: complete':>17}{'partial':>9}")
    for name in tail:
        a, b = tail[name], head[name]
        print(
            f"  {name:<12}{a.sent:>6}{a.complete:>17}{a.partial:>9}{b.complete:>17}{b.partial:>9}"
        )
    totals = [sum(item.complete + item.partial for item in side.values()) for side in (tail, head)]
    sent = sum(item.sent for item in tail.values())
    shares = [f"{total} ({total / sent:.1%})" for total in totals]
    print(f"  {'kept in all':<12}{sent:>6}{shares[0]:>17}{'':>9}{shares[1]:>17}\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--wait", type=int, help="decision_wait in seconds")
    args = parser.parse_args()
    if not BINARY.exists():
        sys.exit("collector not found: run tools/fetch.sh otelcol (Linux only)")
    for wait in [args.wait] if args.wait else [2, 8]:
        show(wait, *run(wait))
    return 0


if __name__ == "__main__":
    sys.exit(main())
