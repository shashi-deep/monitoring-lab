# monitoring-lab

Six small projects on metrics, traces, logs and alerts. Each one takes a problem that is easy to miss,
shows it happening, and tests a fix. All data is synthetic.

| Project | Problem | What it shows | Result |
| --- | --- | --- | --- |
| [01 Alert rule tests](01-alert-rule-tests) | Some alert rules can never fire | `promtool` unit tests for five faulty rules and their fixes | The linter accepts all 5 broken rules. All 5 stay silent during the fault, and all 5 fixed rules fire |
| [02 Cardinality finder](02-cardinality-finder) | One bad label multiplies the time series | How many series each label costs, and which labels only save together | A raw path in a label turns 147 series into 8,003. Estimates match the real count after removing the label |
| [03 TLS expiry exporter](03-tls-expiry-exporter) | The expiry metric disappears when the certificate expires | A handshake that reports problems and does not stop at them | Reads the date from all 11 local servers that send a certificate. A normal verifying client gets 4 |
| [04 Tail sampling](04-otel-tail-sampling) | Head sampling throws away errors | Tail and head sampling of the same traces in a real OpenTelemetry Collector | Tail keeps 300 of 300 error and slow traces, head keeps 35, at about 11% of traces each |
| [05 Dashboards as code](05-dashboards-as-code) | A renamed metric leaves a panel empty | A test that checks each query against the service's own metrics, then loads the dashboard into Grafana | Grafana stores a dashboard with an unparsable query without an error. The test rejects it |
| [06 Log pattern miner](06-log-pattern-miner) | What is new in the logs since the deploy? | Drain log templates, plus a check for new words | Templates alone find 30 of 40 new messages. With the word check, 40 of 40, but with more false reports |

The results come from the commands in each project's README, and the limits are listed there too.

## Run it

You need [uv](https://docs.astral.sh/uv/). It installs Python 3.11 and the packages.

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

CI runs all of it, one job per project, and nothing is skipped there.

| Tool | Version |
| --- | --- |
| Prometheus and promtool | 3.17.0 |
| OpenTelemetry Collector Contrib | 0.167.0 |
| Grafana | 13.4.1 |

## Licence

[MIT](LICENSE)
