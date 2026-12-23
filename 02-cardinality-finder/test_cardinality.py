import http.server
import threading

import cardinality
import local_prometheus
import pytest
import shop

BUCKETS = "http_request_duration_seconds_bucket"


@pytest.fixture(scope="module")
def after():
    return cardinality.parse(shop.page(raw_paths=True))


def test_finds_the_label_that_the_deploy_broke(after):
    before = cardinality.parse(shop.page(raw_paths=False))
    first = cardinality.growth(before, after)[0]
    assert BUCKETS in first
    assert "200 new values of 'route'" in first
    assert cardinality.savings(after[BUCKETS])[0].labels == ("route",)


@pytest.mark.parametrize("dropped", [("route",), ("status",), ("node", "pod"), ("pod",)])
def test_estimate_equals_the_real_page_without_the_label(after, dropped):
    """Remove the label from the shop's code and count what it then exposes."""
    real = cardinality.parse(shop.page(raw_paths=True, drop=dropped))
    for metric, series in after.items():
        if metric in real:
            estimate = len(series) - cardinality.saving(series, dropped).saved
            assert estimate == len(real[metric]), metric


def test_labels_that_move_together_are_reported_as_a_pair(after):
    found = {item.labels: item.saved for item in cardinality.savings(after["http_requests_total"])}
    assert ("pod",) not in found and ("node",) not in found
    assert found[("node", "pod")] > 0


def test_histogram_buckets_are_never_suggested(after):
    for item in cardinality.savings(after[BUCKETS]):
        assert "le" not in item.labels


def test_label_values_with_quotes_commas_and_braces():
    text = 'jobs{q="a\\"b,c}",x="1"} 1\njobs{q="a\\"b,c}",x="2"} 1\n'
    series = cardinality.parse(text)["jobs"]
    assert series[0] == {"q": 'a"b,c}', "x": "1"}
    assert cardinality.series_without(series, ("x",)) == 1


def test_server_shares_compare_active_series_with_active_series(monkeypatch):
    """After a rollout, the head also counts the old series. The share must leave them out."""

    def get(_server, path, **params):
        if path == "status/tsdb":
            largest = [{"name": "jobs", "value": 6}]
            return {"headStats": {"numSeries": 8}, "seriesCountByMetricName": largest}
        if params["query"].startswith("count("):
            return {"result": [{"value": [0, "4"]}]}
        return {"result": [{"metric": {"__name__": "jobs", "pod": pod}} for pod in "abc"]}

    monkeypatch.setattr(cardinality.Prometheus, "get", get)
    lines = cardinality.scan_prometheus("http://prometheus.test", top=5)
    assert "jobs  3 series, 75% of the total" in lines


@pytest.mark.skipif(local_prometheus.MISSING, reason="Prometheus is only available in CI")
def test_against_a_real_prometheus():
    page = {"text": shop.page(raw_paths=True, users=50)}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4")
            self.end_headers()
            self.wfile.write(page["text"].encode())

        def log_message(self, *args):
            pass

    shop_server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=shop_server.serve_forever, daemon=True).start()
    target = f"127.0.0.1:{shop_server.server_port}"
    metric = "http_requests_total"
    first = cardinality.parse(page["text"])[metric]

    with local_prometheus.prometheus(target, "shop") as url:
        server = cardinality.Prometheus(url)
        seen = server.active(metric)
        assert len(seen) == len(first)
        want = {item.labels: item.saved for item in cardinality.savings(first)}
        assert {item.labels: item.saved for item in cardinality.savings(seen)} == want

        # Replace the pods, as a rollout does. The old series stay in the head.
        page["text"] = page["text"].replace("shop-7d9f", "shop-c41b")

        def rolled_out():
            return all("c41b" in series["pod"] for series in server.active(metric))

        local_prometheus.wait_for(rolled_out, "the new pods to be scraped")
        _, largest = server.status(top=10)
        assert len(server.active(metric)) == len(first)
        assert largest[metric] == 2 * len(first)
        print("\n" + "\n".join(cardinality.scan_prometheus(url, top=4)))
    shop_server.shutdown()
