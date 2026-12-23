# 02 Cardinality finder

A command-line tool that finds the metrics and labels that create the most time series. One bad label can
multiply the number of series, and with it the memory Prometheus needs. The tool reads a `/metrics` page or a
Prometheus server and counts how many series would be left without each label.

## Run it

```
uv run python 02-cardinality-finder/demo.py
uv run python 02-cardinality-finder/cardinality.py http://localhost:8000/metrics
uv run python 02-cardinality-finder/cardinality.py new.txt --before old.txt
uv run python 02-cardinality-finder/cardinality.py --prometheus http://localhost:9090
uv run pytest 02-cardinality-finder
```

The demo is a synthetic web shop. A deploy puts the raw path, such as `/users/1042`, in the `route` label instead
of `/users/{id}`. With 200 users, 147 series become 8,003. The start of the output:

```
8003 series in 7 metrics

Growth since the copy saved before the deploy: +7856 series
  +3969    http_request_duration_seconds_bucket         63 -> 4032, 200 new values of 'route'
  +1093    http_requests_created                        27 -> 1120, 200 new values of 'route'
  +1093    http_requests_total                          27 -> 1120, 200 new values of 'route'
  +567     http_request_duration_seconds_count          9 -> 576, 200 new values of 'route'

http_request_duration_seconds_bucket  4032 series, 50% of the total
    drop route                   saves   3990 ( 99%)   202 values, such as '/users/1000'
    drop node + pod              saves   2618 ( 65%)   3 values, such as 'node-0'
http_requests_created  1120 series, 14% of the total
    drop route                   saves   1102 ( 98%)   202 values, such as '/users/1000'
    drop node + pod              saves    578 ( 52%)   3 values, such as 'node-0'
    drop status                  saves    544 ( 49%)   3 values, such as '200'
```

- `node` and `pod` only save together. Each pod runs on one node, so dropping either label alone saves nothing.
  The tool also tries pairs, and lists a pair when neither label saves on its own.
- `http_requests_created` is as big as `http_requests_total`. The Python client exports a `_created` series for
  every counter, histogram and summary by default. It has
  [a switch to turn them off](https://prometheus.github.io/client_python/instrumenting/#disabling-_created-metrics).

## With a Prometheus server

`--prometheus` starts from the
[TSDB status API](https://prometheus.io/docs/prometheus/latest/querying/api/#tsdb-stats) and then asks for the
series of the largest metrics. The status API counts everything in memory, including series that are no longer
scraped. In CI the test replaces all pods once, against a real Prometheus 3.17.0 and a shop with 50 users:

```
metric                                        in head   active   no longer scraped
http_request_duration_seconds_bucket             2184     1092   1092
http_requests_created                             892      446   446
http_requests_total                               892      446   446
http_request_duration_seconds_sum                 312      156   156
```

A large last column means churn, for example a pod name in a label and frequent deploys. Dropping another label
does not fix that. The savings and percentages below this table count active series only.

## How it works

For each label, the tool removes it from every series and counts the distinct label sets that remain. A test
checks the estimate: it removes the label from the shop's code, renders the page again, and compares the real count
for every metric. `le` and `quantile` are never suggested, because a histogram or summary is useless without them.

## Limits

- It does not know whether a dashboard or alert uses a label.
  [`mimirtool analyze`](https://grafana.com/docs/mimir/latest/manage/tools/mimirtool/#analyze) can find unused
  metrics.
- Do not remove the label with `labeldrop` alone. The Prometheus docs
  [warn](https://prometheus.io/docs/prometheus/latest/configuration/configuration/#relabel_config) that series
  must stay unique afterwards. Fix the application, or aggregate with a recording rule.
- Only single labels and pairs are tried, and pairs only among the 8 labels with the most values.
- Server mode downloads every active series of the metrics it shows, so start with a low `--top`.
- `promtool tsdb analyze` gives similar statistics for a data directory on disk.
