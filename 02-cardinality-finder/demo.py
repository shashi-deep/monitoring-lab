"""Compare the shop's /metrics page before and after the deploy."""

import tempfile
from pathlib import Path

import cardinality
import shop

with tempfile.TemporaryDirectory() as tmp:
    before, after = Path(tmp, "before.txt"), Path(tmp, "after.txt")
    before.write_text(shop.page(raw_paths=False), "utf-8")
    after.write_text(shop.page(raw_paths=True), "utf-8")
    lines = cardinality.scan_page(str(after), str(before), top=4)
    print("\n".join(lines).replace(str(before), "the copy saved before the deploy"))
