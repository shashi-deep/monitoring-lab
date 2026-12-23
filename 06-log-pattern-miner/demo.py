"""Compare a log from before a deploy with one from after it. The deploy changes four things."""

import synthetic
from miner import compare, describe

BAD = "Payment rejected for order {num}"
TIMEOUT = "Gateway timeout after {ms}"
RELOAD = "Config reloaded"
NEW = "Stock service returned status {num} for item {item}"

before_templates = [template for template in synthetic.SHOP if template != BAD]
after_templates = [template for template in synthetic.SHOP if template not in (BAD, RELOAD)]

before = synthetic.generate(before_templates, 5_000, seed=11)
after = synthetic.generate(
    after_templates, 10_000, seed=12, weights={BAD: 0.05, NEW: 0.02, TIMEOUT: 0.5}
)
print(f"before: {len(before)} lines, after: {len(after)} lines (twice the traffic)\n")
for change in compare([line for _, line in before], [line for _, line in after]):
    print(describe(change))
