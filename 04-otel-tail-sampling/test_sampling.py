import json
import os

import pytest
import run
import traces

needs_collector = pytest.mark.skipif(
    not run.BINARY.exists() and not os.environ.get("CI"),
    reason="the Collector is only available in CI",
)


def test_generated_groups_are_what_they_claim():
    groups = traces.generate()
    for name, group in groups.items():
        assert len(group) == traces.GROUPS[name]
        for root, stock, payment in group:
            assert {stock.parent, payment.parent} == {root.id}
            slow = (root.end_ns - root.start_ns) > 1_000_000_000
            assert slow == (name == "slow")
            assert root.status == traces.OK
            assert (payment.status == traces.ERROR) == ("error" in name)


def test_output_reader_counts_complete_and_partial_traces(tmp_path):
    groups = {"error": traces.generate()["error"][:3]}
    first, second, _ = groups["error"]
    path = tmp_path / "out.jsonl"
    path.write_bytes(traces.payload(first) + b"\n" + traces.payload(second[:1]) + b"\n")
    assert json.loads(path.read_text().splitlines()[0])["resourceSpans"]
    assert run.count(groups, traces.read_output(path)) == {"error": run.Count(3, 1, 1)}


@pytest.fixture(scope="module")
def long_wait():
    return run.run(wait=8)


@needs_collector
def test_tail_sampling_keeps_every_error_and_slow_trace(long_wait):
    tail, _ = long_wait
    for name in ("error", "slow", "late error"):
        assert tail[name] == run.Count(100, complete=100, partial=0)


@needs_collector
def test_the_rest_is_sampled_at_about_five_percent(long_wait):
    tail, _ = long_wait
    assert tail["normal"].partial == 0
    assert 0.035 < tail["normal"].complete / tail["normal"].sent < 0.065


@needs_collector
def test_head_sampling_loses_most_errors(long_wait):
    _, head = long_wait
    for name in ("error", "slow", "late error"):
        assert head[name].complete < 30


@needs_collector
def test_a_short_wait_loses_errors_that_arrive_late():
    tail, _ = run.run(wait=2)
    assert tail["error"].complete == 100
    assert tail["late error"].complete < 30
