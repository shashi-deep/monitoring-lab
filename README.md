# monitoring-lab

Reproductions of monitoring problems that stay hidden until an incident: alert rules that cannot fire, metrics
that disappear, traces that were never stored and dashboards that have gone empty. Each project shows the problem
with synthetic data and tests a way to detect or avoid it.

| Project | Problem | Approach and result |
| --- | --- | --- |
| [01 Alert rule tests](01-alert-rule-tests) | Some alert rules pass the linter and can never fire | `promtool` unit tests that show each faulty rule staying silent during the fault, and a corrected rule that fires |
| [02 Cardinality finder](02-cardinality-finder) | One bad label multiplies the number of time series | Counts how many series each label costs, and finds labels that only save together. In the example, a raw path in a label turns 147 series into 8,003 |
| [03 TLS expiry exporter](03-tls-expiry-exporter) | The expiry metric disappears when the certificate expires | An exporter that completes the handshake with a bad certificate and reports both the date and the problem. It reads the date from all 11 test servers that send a certificate, against 4 for a verifying client |
| [04 Tail sampling](04-otel-tail-sampling) | Head sampling drops errors at the same rate as everything else | The same traces through tail and head sampling in a real OpenTelemetry Collector. Tail sampling keeps 300 of 300 error and slow traces, head sampling 35, at about the same volume |
| [05 Dashboards as code](05-dashboards-as-code) | A renamed metric leaves a dashboard panel empty | Dashboards built in Python, and a test that checks every query against the metrics of the service. Grafana itself stores a dashboard with an invalid query without an error |
| [06 Log pattern miner](06-log-pattern-miner) | It is hard to see what is new in the logs after a deploy | Log templates with the Drain algorithm, plus a check for new words. Templates alone find 30 of 40 new messages. The word check finds all 40, but adds false reports |

## Run it

The only requirement is [uv](https://docs.astral.sh/uv/), which installs Python 3.11 and the packages.

```
uv run pytest
uv run python 02-cardinality-finder/demo.py
uv run python 03-tls-expiry-exporter/demo.py
uv run python 05-dashboards-as-code/demo.py
uv run python 06-log-pattern-miner/demo.py
```

These work on Windows and Linux. Tests that need Prometheus, Grafana or the OpenTelemetry Collector are
skipped if the program is not in `bin/`. On Linux, this downloads the pinned versions and checks their
SHA-256:

```
tools/fetch.sh prometheus
tools/fetch.sh otelcol
tools/fetch.sh grafana
uv run python 01-alert-rule-tests/check.py
uv run python 04-otel-tail-sampling/run.py
```

| Tool | Version |
| --- | --- |
| Prometheus and promtool | 3.17.0 |
| OpenTelemetry Collector Contrib | 0.167.0 |
| Grafana | 13.4.1 |

## Layout

Each numbered folder has a README with results and limits, the source files, and the tests next to them in
`test_*.py`. `tools/` holds the download script and a helper that starts a local Prometheus for tests.

[CI](.github/workflows/ci.yml) runs one job per project on Linux with the real binaries, and no test is skipped
there. It also prints the output that the READMEs show.

## Scope and limits

- All metrics, traces, logs, certificates and services are synthetic and run on one machine.
- The faults, the logs and the tools that detect them have the same author. The results show that the methods
  work on known cases, not how often they would succeed on other systems.
- Where an established tool covers the same problem, the README of that project names it.

## Licence

[MIT](LICENSE)
