"""Start the pinned Prometheus from ./bin against local targets, for tests that run in CI."""

from __future__ import annotations

import contextlib
import json
import os
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path

BINARY = Path(__file__).parent.parent / "bin" / "prometheus" / "prometheus"
MISSING = not BINARY.exists() and not os.environ.get("CI")  # in CI, a missing binary must fail


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for(check: Callable[[], object], what: str, seconds: float = 30):
    """Poll until `check` returns something true. Connection errors count as not yet."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        with contextlib.suppress(urllib.error.URLError, ConnectionError, TimeoutError):
            if result := check():
                return result
        time.sleep(0.25)
    raise TimeoutError(f"gave up waiting for {what}")


def query(url: str, expr: str) -> list[dict]:
    params = urllib.parse.urlencode({"query": expr})
    with urllib.request.urlopen(f"{url}/api/v1/query?{params}", timeout=10) as response:
        return json.load(response)["data"]["result"]


@contextlib.contextmanager
def prometheus(target: str, job: str) -> Iterator[str]:
    """Scrape one host:port every second. Yields the server's URL once the target is up."""
    port = free_port()
    with tempfile.TemporaryDirectory() as tmp:
        config = {
            "global": {"scrape_interval": "1s"},
            "scrape_configs": [{"job_name": job, "static_configs": [{"targets": [target]}]}],
        }
        Path(tmp, "prometheus.yml").write_text(json.dumps(config))  # JSON is valid YAML
        command = [
            str(BINARY),
            f"--config.file={tmp}/prometheus.yml",
            f"--storage.tsdb.path={tmp}/data",
            f"--web.listen-address=127.0.0.1:{port}",
        ]
        with open(Path(tmp, "prometheus.log"), "w") as log:
            process = subprocess.Popen(command, stdout=log, stderr=log)
        url = f"http://127.0.0.1:{port}"
        try:
            wait_for(lambda: query(url, f'up{{job="{job}"}} == 1'), "the first scrape")
            yield url
        finally:
            process.terminate()
            process.wait(15)
