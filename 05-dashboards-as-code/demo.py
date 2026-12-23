"""Break the dashboard in the ways a renamed metric or a typo would, and check it each time."""

import copy

from check_queries import catalog, check_dashboard
from dashboards import shop_service
from shop_app import Shop

EDITS = [
    ("nothing", "", ""),
    ("metric renamed in the app", "http_requests_total", "http_server_requests_total"),
    ("label renamed in the app", "status=~", "code=~"),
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
