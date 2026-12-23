# 01 Alert rule tests

Unit tests for Prometheus alert rules that load without an error, pass the linter and can never fire. Such a rule
is usually found only when an outage passes without a page. Each case has a faulty rule, a `promtool` test that
shows it staying silent during the fault, and a corrected rule that fires.

## Run it

This needs [uv](https://docs.astral.sh/uv/) and Linux. The script downloads Prometheus 3.17.0 and checks its
SHA-256.

```
tools/fetch.sh prometheus
uv run python 01-alert-rule-tests/check.py
uv run pytest 01-alert-rule-tests
```

Output from CI. `check rules` is `promtool check rules`, the usual lint step:

```
case             rule    check rules  during the fault  when healthy
first-error      broken  ok           SILENT            quiet
first-error      fixed   ok           fires             quiet
for-never-met    broken  ok           SILENT            quiet
for-never-met    fixed   ok           fires             quiet
label-mismatch   broken  ok           SILENT            quiet
label-mismatch   fixed   ok           fires             quiet
missing-target   broken  ok           SILENT            quiet
missing-target   fixed   ok           fires             quiet
short-window     broken  ok           SILENT            quiet
short-window     fixed   ok           fires             quiet
```

The linter passes every broken rule.

## The faults

| Case | Broken | Why it is silent | Fixed |
| --- | --- | --- | --- |
| missing-target | `up{job="payments"} == 0` | The target left service discovery, so there is no `up` series to compare | add `or absent(up{job="payments"})` |
| short-window | `rate(x[1m])`, scraped every minute | The window holds one sample. `rate()` needs two | `rate(x[5m])` |
| for-never-met | `up == 0` with `for: 5m` | The target is down 3 minutes in every 5, and each recovery resets the timer | `avg_over_time(up[15m]) < 0.9` |
| label-mismatch | `sum by (job, code) (errors) / sum by (job) (requests)` | Only one side has `code`, so no pair matches | `sum by (job)` on both sides |
| first-error | `increase(failures[10m]) > 0` | The client creates the series at the first failure, so it starts at 1 and does not increase | add `or (failures unless failures offset 10m) > 0` |

## How it works

`check.py` copies one rule file and the case's `test.yml` to a temporary folder and runs `promtool test rules` on
them. The same test runs against both versions of the rule. For the broken rule it also checks that promtool
reported `got:[]`, meaning no alert at all, so that a typo in the test cannot pass for a silent rule. A second
scenario checks that both rules stay quiet when the service is healthy.

`anchored.yml` tests another fix for the short window. With the
[`anchored` modifier](https://prometheus.io/docs/prometheus/latest/querying/basics/#extended-range-selectors),
`rate(x[1m] anchored)` also uses the last sample before the window. In the test it returns the correct rate, 1 per
second, where the plain `rate(x[1m])` returns nothing.

## Limits

- `absent()` only fires when every matching target is gone. To notice one missing target out of three, compare
  `count(up{job="payments"})` with the expected number.
- The `first-error` fix also fires for old failures when a target returns after a long gap in scraping. If the
  application can be changed, creating the counter at 0 when the program starts is better.
- Unit tests only use the series in the test file. They cannot show that a metric name is wrong in production.
  [pint](https://github.com/cloudflare/pint) can, because it asks a running Prometheus. It has checks for missing
  series, short `rate()` windows and mismatched labels.

## Sources

- [Unit testing for rules](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/)
- [Prometheus 3 migration guide](https://prometheus.io/docs/prometheus/latest/migration/): why an evenly scraped
  `[1m]` window now always holds exactly one sample
- pint checks: [series](https://cloudflare.github.io/pint/checks/promql/series.html),
  [rate](https://cloudflare.github.io/pint/checks/promql/rate.html),
  [vector matching](https://cloudflare.github.io/pint/checks/promql/vector_matching.html)
