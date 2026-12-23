"""Run each case's promtool test against the broken rule and the fixed rule.

    python check.py [--promtool PATH]

Exit 0 only if every broken rule stays silent during the fault and every fixed rule fires.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).parent
CASES = sorted(path.name for path in (HERE / "cases").iterdir())
FAULT = "fires on the fault"
HEALTHY = "quiet when healthy"


@dataclass
class Result:
    lint_ok: bool  # promtool check rules
    fires: bool  # the alert fires during the fault
    quiet: bool  # the alert stays quiet when nothing is wrong
    silent: bool  # during the fault, promtool saw no alert at all
    output: str


def find_promtool() -> str | None:
    local = HERE.parent / "bin" / "prometheus" / "promtool"
    return os.environ.get("PROMTOOL") or (str(local) if local.exists() else None)


def run_case(case: str, version: str, promtool: str) -> Result:
    """Test one version ('broken' or 'fixed') of a case's rule."""
    source = HERE / "cases" / case
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(source / f"{version}.yml", Path(tmp, "rules.yml"))
        shutil.copy(source / "test.yml", tmp)

        def run(*args: str) -> subprocess.CompletedProcess:
            return subprocess.run(
                [promtool, *args], cwd=tmp, capture_output=True, text=True, timeout=30
            )

        lint = run("check", "rules", "rules.yml")
        fault = run("test", "rules", "--run", FAULT, "test.yml")
        healthy = run("test", "rules", "--run", HEALTHY, "test.yml")
    output = (fault.stdout + fault.stderr).strip()
    return Result(
        lint_ok=lint.returncode == 0,
        fires=fault.returncode == 0,
        quiet=healthy.returncode == 0,
        silent=fault.returncode != 0 and "got:[]" in output,
        output=output,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--promtool", default=find_promtool())
    args = parser.parse_args()
    if not args.promtool:
        sys.exit("promtool not found: run tools/fetch.sh prometheus, or set PROMTOOL")

    print(f"{'case':<16} {'rule':<7} {'check rules':<12} {'during the fault':<17} when healthy")
    ok = True
    for case in CASES:
        for version in ("broken", "fixed"):
            result = run_case(case, version, args.promtool)
            fault = "fires" if result.fires else "SILENT" if result.silent else "ERROR"
            lint = "ok" if result.lint_ok else "FAILED"
            healthy = "quiet" if result.quiet else "FIRES"
            print(f"{case:<16} {version:<7} {lint:<12} {fault:<17} {healthy}")
            expected = "SILENT" if version == "broken" else "fires"
            ok = ok and result.lint_ok and result.quiet and fault == expected
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
