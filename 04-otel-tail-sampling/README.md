# 04 Tail sampling with the OpenTelemetry Collector

Storing every trace is expensive, so most are thrown away. Head sampling decides from the trace id when
a trace starts, before anyone knows whether it will fail, so it drops errors at the same rate as
everything else. Tail sampling waits for the whole trace and then decides. This project sends the same
traces through both in a real Collector and counts what is left.

## Run it

You need [uv](https://docs.astral.sh/uv/) and Linux. The script downloads Collector Contrib 0.167.0 and
checks its SHA-256.

```
tools/fetch.sh otelcol
uv run python 04-otel-tail-sampling/run.py
uv run pytest 04-otel-tail-sampling
```

Output from CI. The traces are synthetic, with three spans each. The policy keeps errors, traces longer
than one second, and 5% of the rest. Head sampling is set to 10%, to give a similar volume:

```
decision_wait 2s, late spans arrive after 4s
  traces        sent   tail: complete  partial   head: complete  partial
  normal        4500              233        0              486        0
  error          100              100        0               11        0
  slow           100              100        0               15        0
  late error     100                4        0                9        0
  kept in all   4800       437 (9.1%)               521 (10.9%)

decision_wait 8s, late spans arrive after 4s
  traces        sent   tail: complete  partial   head: complete  partial
  normal        4500              233        0              486        0
  error          100              100        0               11        0
  slow           100              100        0               15        0
  late error     100              100        0                9        0
  kept in all   4800      533 (11.1%)               521 (10.9%)
```

With the longer wait, tail sampling kept all 300 error and slow traces. Head sampling kept 35 of them,
from about the same number of stored traces.

## The setting that is easy to get wrong

`decision_wait` is how long the Collector holds a trace after its first span. If the failing span
arrives after the decision, the error is not seen. With a 2 second wait, 96 of the 100 traces whose
error span came 4 seconds late were dropped. The policies were the same in both runs. The wait must
cover your slowest trace plus the delay of a slow exporter.

The error is on a child span, and the root span says OK. The `status_code` policy still keeps these
traces.

## How it works

- `collector.yaml` has one receiver and two pipelines. Both samplers get the same spans.
- `traces.py` builds the traces with a fixed seed and sends them as OTLP/HTTP JSON. It uses only the
  standard library. Child spans go in a different request from their root, as they would if they came
  from different services.
- Each pipeline writes to a file. `run.py` matches the trace and span ids in it against what was sent,
  so a trace that lost a span counts as partial.
- The tests require 100 of 100 in each group. With the `errors` policy removed, only 5 of 100 error
  traces were kept and two tests failed.

The head sampler here is the Collector's `probabilistic_sampler`. It also decides from the trace id
alone, like the ratio sampler in an SDK, but it runs later, so it does not save the application any work.

## Limits

- Tail sampling keeps every open trace in memory. When there are more than `num_traces`, the oldest are
  removed before a decision. Watch `otelcol_processor_tail_sampling_sampling_trace_dropped_too_early`.
- All spans of a trace must reach the same Collector. With more than one, put a layer with the
  `loadbalancing` exporter in front.
- The stored traces are not a fair sample. Do not calculate an error rate from them. Use metrics.
- This is a test of the policy with 4,800 traces. It is not a load test.

## Sources

- [Tail sampling processor 0.167.0](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.167.0/processor/tailsamplingprocessor/README.md)
- [Probabilistic sampler 0.167.0](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.167.0/processor/probabilisticsamplerprocessor/README.md)
- [OpenTelemetry: sampling](https://opentelemetry.io/docs/concepts/sampling/)
