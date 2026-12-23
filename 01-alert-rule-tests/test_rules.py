import os
import subprocess

import pytest
import yaml
from check import CASES, FAULT, HEALTHY, HERE, find_promtool, run_case

PROMTOOL = find_promtool()
needs_promtool = pytest.mark.skipif(
    PROMTOOL is None and not os.environ.get("CI"), reason="promtool is only available in CI"
)


@pytest.mark.parametrize("case", CASES)
def test_each_case_has_both_scenarios(case):
    """promtool passes when --run matches nothing, so make sure the names are there."""
    test = yaml.safe_load((HERE / "cases" / case / "test.yml").read_text())
    assert [group["name"] for group in test["tests"]] == [FAULT, HEALTHY]


@pytest.mark.parametrize("case", CASES)
def test_broken_and_fixed_differ_only_in_the_expression(case):
    broken, fixed = (
        yaml.safe_load((HERE / "cases" / case / f"{version}.yml").read_text())["groups"][0][
            "rules"
        ][0]
        for version in ("broken", "fixed")
    )
    assert broken.pop("expr") != fixed.pop("expr")
    assert broken == fixed


@needs_promtool
@pytest.mark.parametrize("case", CASES)
def test_broken_rule_is_valid_but_silent(case):
    result = run_case(case, "broken", PROMTOOL)
    assert result.lint_ok and result.quiet
    assert result.silent, result.output


@needs_promtool
@pytest.mark.parametrize("case", CASES)
def test_fixed_rule_fires_and_stays_quiet_when_healthy(case):
    result = run_case(case, "fixed", PROMTOOL)
    assert result.lint_ok and result.quiet
    assert result.fires, result.output


@needs_promtool
def test_anchored_modifier_also_fixes_the_short_window():
    command = [PROMTOOL, "test", "rules", str(HERE / "anchored.yml")]
    done = subprocess.run(command, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stdout + done.stderr
