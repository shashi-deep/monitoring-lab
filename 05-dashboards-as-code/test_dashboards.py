import copy
import json
import os

import dashboards
import grafana
import pytest
from check_queries import catalog, check_dashboard, check_query, queries
from shop_app import Shop

LINT_ONLY = not grafana.HOME.exists() and not os.environ.get("CI")


@pytest.fixture(scope="module")
def known():
    shop = Shop()
    for _ in range(50):
        shop.serve_one()
    return catalog(shop.registry)


@pytest.mark.parametrize("dashboard", dashboards.DASHBOARDS, ids=lambda d: d["uid"])
def test_every_query_parses_and_uses_real_metrics(dashboard, known):
    assert len(list(queries(dashboard))) >= len(dashboard["panels"])
    assert check_dashboard(dashboard, known) == []


@pytest.mark.parametrize("dashboard", dashboards.DASHBOARDS, ids=lambda d: d["uid"])
def test_layout(dashboard):
    cells = set()
    for panel in dashboard["panels"]:
        at = panel["gridPos"]
        assert at["x"] + at["w"] <= dashboards.COLUMNS
        mine = {
            (x, y)
            for x in range(at["x"], at["x"] + at["w"])
            for y in range(at["y"], at["y"] + at["h"])
        }
        assert not cells & mine, f"{panel['title']} overlaps another panel"
        cells |= mine
    ids = [panel["id"] for panel in dashboard["panels"]]
    assert len(set(ids)) == len(ids)


def test_output_is_the_same_every_time(tmp_path):
    dashboards.main(str(tmp_path / "a"))
    dashboards.main(str(tmp_path / "b"))
    for item in dashboards.DASHBOARDS:
        first, second = (tmp_path / folder / f"{item['uid']}.json" for folder in "ab")
        assert first.read_bytes() == second.read_bytes()
        assert json.loads(first.read_text()) == item


@pytest.mark.parametrize(
    ("expr", "problem"),
    [
        ("rate(http_requests[5m])", "no metric named http_requests"),
        ('up{jbo="shop"}', "up has no label 'jbo'"),
        ("sum by (path) (http_requests_total)", "groups by 'path'"),
        ("sum(rate(http_requests_total[5m])", "does not parse"),
        ("rate(http_requests_total)", "does not parse: expected type matrix"),
        ('{__name__=~"http_.*"}', "without a metric name cannot be checked"),
        ('up{job="$nope"}', "variable $nope is not defined"),
        ("up{job=~'${nope:regex}'}", "variable $nope is not defined"),
        ("histogram_quantile(0.9, sum(http_request_duration_seconds_bucket))", "'le' label"),
        (
            "histogram_quantile(0.9, sum without (le) (http_request_duration_seconds_bucket))",
            "'le' label",
        ),
    ],
)
def test_mistakes_are_named(expr, problem, known):
    assert any(problem in found for found in check_query(expr, known, {"route"}))


@pytest.mark.parametrize(
    "expr",
    [
        "sum without (status) (rate(http_requests_total[$__rate_interval]))",
        "histogram_quantile(0.9, sum without (route) (http_request_duration_seconds_bucket))",
        "histogram_quantile(0.9, http_request_duration_seconds_bucket)",
        "increase(http_requests_total[$__range]) + increase(http_requests_total[${__range}])",
        'job_queue_depth{queue=~"${route}"} > 5 and on (instance) up == 1',
    ],
)
def test_correct_queries_pass(expr, known):
    assert check_query(expr, known, {"route"}) == []


def test_variable_must_name_a_real_label(known):
    broken = copy.deepcopy(dashboards.DASHBOARDS[0])
    broken["templating"]["list"][0]["query"]["query"] = "label_values(http_requests_total, path)"
    assert "no http_requests_total series has label 'path'" in check_dashboard(broken, known)[0]


def test_an_unsupported_variable_query_is_named(known):
    broken = copy.deepcopy(dashboards.DASHBOARDS[0])
    broken["templating"]["list"][0]["query"]["query"] = "metrics(http_.*)"
    assert "variable $route: only label_values" in check_dashboard(broken, known)[0]


@pytest.fixture(scope="module")
def server():
    if LINT_ONLY:
        pytest.skip("Grafana is only available in CI")
    with grafana.stack() as running:
        yield running


@pytest.mark.parametrize("dashboard", dashboards.DASHBOARDS, ids=lambda d: d["uid"])
def test_grafana_stores_the_dashboard_and_every_query_returns_data(dashboard, server):
    stored = server.load(dashboard)
    assert list(queries(stored)) == list(queries(dashboard))
    assert stored["templating"]["list"][0]["name"] == "route"
    for where, expr in queries(dashboard):
        assert server.rows(expr) > 0, where


def test_grafana_stores_a_broken_dashboard_without_an_error(server, known):
    """This is why the checks have to happen before the dashboard is loaded."""
    broken = copy.deepcopy(dashboards.DASHBOARDS[0])
    broken["uid"] = "broken"
    renamed, unparsable = broken["panels"][0]["targets"][0], broken["panels"][1]["targets"][0]
    renamed["expr"] = "sum(rate(http_server_requests_total[$__rate_interval]))"
    unparsable["expr"] = "sum(rate(http_requests_total[$__rate_interval])"
    assert len(check_dashboard(broken, known)) == 2

    assert list(queries(server.load(broken))) == list(queries(broken))
    assert server.rows(renamed["expr"]) == 0
    with pytest.raises(ValueError, match="parse error"):
        server.rows(unparsable["expr"])
