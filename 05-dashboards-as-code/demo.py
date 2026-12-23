"""Put mistakes into the dashboard, such as an outdated metric name, and check it each time."""

import copy

from check_queries import catalog, check_dashboard
from dashboards import shop_service
from shop_app import Shop

EDITS = [
    ("nothing", "", ""),
    ("metric the app does not have", "http_requests_total", "http_server_requests_total"),
    ("label the metric does not have", "status=~", "code=~"),
    ("`le` lost from the sum", "sum by (le)", "sum"),
    ("bracket missing", "[$__rate_interval]))", "[$__rate_interval])"),
    ("variable misspelled", "$route", "$rout"),
]

shop = Shop()
shop.serve_one()
known = catalog(shop.registry)
for name, old, new in EDITS:
    dashboard = copy.deepcopy(shop_service())
    for panel in dashboard["panels"]:
        for target in panel["targets"]:
            target["expr"] = target["expr"].replace(old, new) if old else target["expr"]
    problems = check_dashboard(dashboard, known)
    print(f"{name}: {len(problems) or 'no'} problem{'' if len(problems) == 1 else 's'}")
    for problem in problems[:2]:
        print(f"    {problem}")
