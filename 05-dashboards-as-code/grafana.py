"""Load the dashboards into a throwaway local Grafana and run every query through it.

python grafana.py        needs Linux and the pinned binaries:
                         tools/fetch.sh prometheus && tools/fetch.sh grafana
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import dashboards
import shop_app
from check_queries import VARIABLE, queries
from local_prometheus import free_port, prometheus, wait_for

HOME = Path(__file__).parent.parent / "bin" / "grafana"
API = "/apis/dashboard.grafana.app/v1/namespaces/default/dashboards"


class Grafana:
    def __init__(self, url: str) -> None:
        self.url = url

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        request = urllib.request.Request(
            self.url + path,
            method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)

    def load(self, dashboard: dict) -> dict:
        """Create a dashboard and return what Grafana stored."""
        spec = {key: value for key, value in dashboard.items() if key != "uid"}
        self.call("POST", API, {"metadata": {"name": dashboard["uid"]}, "spec": spec})
        return self.call("GET", f"{API}/{dashboard['uid']}")["spec"]

    def rows(self, expr: str) -> int:
        """Run one query as a panel would and return how many points came back."""
        query = {
            "refId": "A",
            "datasource": dashboards.PROMETHEUS,
            # The browser fills in dashboard variables. `.*` is what "All" sends.
            "expr": VARIABLE.sub(
                lambda m: m[0] if m[0].startswith(("$__", "${__")) else ".*", expr
            ),
            "range": True,
            "intervalMs": 1000,
            "maxDataPoints": 100,
        }
        body = {"queries": [query], "from": "now-1m", "to": "now"}
        try:
            result = self.call("POST", "/api/ds/query", body)["results"]["A"]
        except urllib.error.HTTPError as error:
            result = json.load(error).get("results", {}).get("A", {"error": str(error)})
        if "error" in result:
            raise ValueError(result["error"])
        columns = [frame["data"]["values"] for frame in result["frames"]]
        return sum(len(values[0]) for values in columns if values)


@contextlib.contextmanager
def grafana(prometheus_url: str) -> Iterator[Grafana]:
    port = free_port()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        sources = Path(tmp, "provisioning", "datasources")
        sources.mkdir(parents=True)
        source = {"name": "Prometheus", "access": "proxy", "url": prometheus_url}
        source |= dashboards.PROMETHEUS | {"jsonData": {"timeInterval": "1s"}}
        config = {"apiVersion": 1, "datasources": [source]}
        (sources / "prometheus.yaml").write_text(json.dumps(config))
        env = {
            **os.environ,
            "GF_SERVER_HTTP_ADDR": "127.0.0.1",
            "GF_SERVER_HTTP_PORT": str(port),
            "GF_PATHS_DATA": f"{tmp}/data",
            "GF_PATHS_LOGS": f"{tmp}/logs",
            "GF_PATHS_PROVISIONING": f"{tmp}/provisioning",
            "GF_AUTH_ANONYMOUS_ENABLED": "true",  # local and thrown away after the run
            "GF_AUTH_ANONYMOUS_ORG_ROLE": "Admin",
            "GF_ANALYTICS_REPORTING_ENABLED": "false",
            "GF_ANALYTICS_CHECK_FOR_UPDATES": "false",
        }
        with open(Path(tmp, "grafana.log"), "w") as log:
            command = [str(HOME / "bin" / "grafana"), "server", "--homepath", str(HOME)]
            process = subprocess.Popen(command, env=env, stdout=log, stderr=log)
        server = Grafana(f"http://127.0.0.1:{port}")
        try:
            wait_for(lambda: server.call("GET", API), "Grafana", 90)
            yield server
        except TimeoutError:
            print(Path(tmp, "grafana.log").read_text()[-5000:])
            raise
        finally:
            process.terminate()
            process.wait(30)


@contextlib.contextmanager
def stack() -> Iterator[Grafana]:
    """The shop, a Prometheus that scrapes it, and Grafana."""
    port = free_port()
    shop_app.run(port)
    with prometheus(f"127.0.0.1:{port}", "shop") as url, grafana(url) as server:
        time.sleep(10)  # let rate() have some samples
        yield server


def main() -> None:
    with stack() as server:
        version = server.call("GET", "/api/health")["version"]
        for dashboard in dashboards.DASHBOARDS:
            stored = server.load(dashboard)
            print(f"Grafana {version} stored {stored['title']!r}, {len(stored['panels'])} panels")
            for where, expr in queries(dashboard):
                print(f"  {where:<20} {server.rows(expr):>4} points")


if __name__ == "__main__":
    main()
