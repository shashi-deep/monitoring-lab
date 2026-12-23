# 05 Dashboards as code

Someone renames a metric, and a dashboard panel goes empty. Nobody notices until an incident. Grafana
does not help, because it stores a dashboard without checking its queries. Here the dashboards are
built in Python, and a test checks every query against the metrics that the service really exposes.

## Run it

```
uv run python 05-dashboards-as-code/demo.py
uv run python 05-dashboards-as-code/dashboards.py out     # writes the JSON files
uv run pytest 05-dashboards-as-code
```

The demo breaks the dashboard in five ways and runs the check each time. It prints at most two
problems for each:

```
nothing: no problems
metric renamed in the app: 2 problems
    Requests (A): no metric named http_server_requests_total
    Errors (A): no metric named http_server_requests_total
label renamed in the app: 1 problem
    Errors (A): http_requests_total has no label 'code'
`le` lost from the sum: 2 problems
    Latency (A): histogram_quantile needs the 'le' label, but the aggregation drops it
    Latency (B): histogram_quantile needs the 'le' label, but the aggregation drops it
bracket missing: 4 problems
    Requests (A): does not parse: unclosed left parenthesis
    Errors (A): does not parse: unclosed left parenthesis
variable misspelled: 4 problems
    Requests (A): variable $rout is not defined
    Errors (A): variable $rout is not defined
```

## In a real Grafana

CI starts the synthetic shop, Prometheus 3.17.0 and Grafana 13.4.1 (both checked by SHA-256). It loads
the dashboard through the API, reads it back, and runs each query through Grafana. The point counts
change a little with timing:

```
Grafana 13.4.1 stored 'Shop: service health', 4 panels
  Requests (A)           45 points
  Errors (A)             45 points
  Latency (A)            15 points
  Latency (B)            15 points
  Jobs waiting (A)       16 points
```

Another test loads a dashboard with a renamed metric and a query that does not parse. Grafana stores
both without an error. The first query then returns no data, and the second returns a parse error.

To repeat this on Linux:

```
tools/fetch.sh prometheus && tools/fetch.sh grafana       # Grafana is a 500 MB download
PYTHONPATH=tools uv run python 05-dashboards-as-code/grafana.py
```

## How it works

- `dashboards.py` has a few functions that return plain dictionaries, and `shop_service()`, which uses
  them. Panel ids and positions are calculated, and the output is the same on every run.
- `check_queries.py` renders the service's `/metrics` page and lists its metrics and labels. It fills in
  Grafana's variables, parses each query with [promql-parser](https://pypi.org/project/promql-parser/),
  and walks through the syntax tree.
- It reports unknown metrics, labels and variables, grouping by a label that does not exist, and a
  `histogram_quantile` that has lost its `le` label.

## Limits

- It checks names, not meaning. A query can be valid and still answer the wrong question.
- Metrics from recording rules or other exporters are unknown to it. Add them to the catalog.
- A metric that the service creates only on first use is missing from the page until then. The shop
  creates its error counters at 0 for this reason, which also helps alerts (see
  [project 01](../01-alert-rule-tests)).
- `label_values(metric, label)` is the only kind of variable query it understands.
- The parser is a separate implementation of PromQL. Version 0.12.0 rejects the `anchored` modifier.

## Prior art

[Grafana Foundation SDK](https://github.com/grafana/grafana-foundation-sdk) and
[grafanalib](https://github.com/weaveworks/grafanalib) are full libraries for building dashboards. Use
one of them for more than a few panels.
[dashboard-linter](https://github.com/grafana/dashboard-linter) checks PromQL syntax and good practice.
Its rule list has no check for whether a metric exists. The API used here is the
[dashboard API v1](https://grafana.com/docs/grafana/latest/developer-resources/api-reference/http-api/dashboard/).
