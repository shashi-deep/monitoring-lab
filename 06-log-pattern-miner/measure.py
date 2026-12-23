"""Measure grouping accuracy on the labelled synthetic logs.

Grouping accuracy (Zhu et al., ICSE-SEIP 2019, who call it parsing accuracy): a line counts as
correct only if its group holds exactly the lines that share its true template.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Hashable

import synthetic
from miner import Miner, compare, tokenize


def grouping_accuracy(truth: list[str], groups: list[Hashable]) -> float:
    want, got = defaultdict(set), defaultdict(set)
    for index, (template, group) in enumerate(zip(truth, groups, strict=True)):
        want[template].add(index)
        got[group].add(index)
    exact = {frozenset(members) for members in want.values()}
    return sum(len(members) for members in got.values() if frozenset(members) in exact) / len(truth)


def drain(lines: list[str], threshold: float = 0.4, mask: bool = True) -> list[Hashable]:
    miner = Miner(threshold)
    return [miner.add(tokenize(line, mask)) for line in lines]


def score(name: str, method, seed: int = 1, count: int = 10_000) -> float:
    truth, lines = zip(*synthetic.generate(synthetic.LOGS[name], count, seed), strict=True)
    return grouping_accuracy(truth, method(lines))


def leave_one_out(name: str, kinds: set[str], seed: int = 3) -> list[str]:
    """Hide each template from the log before the deploy. Return the ones `compare` misses."""
    missed = []
    for index, hidden in enumerate(synthetic.LOGS[name]):
        rest = [template for template in synthetic.LOGS[name] if template != hidden]
        before = [line for _, line in synthetic.generate(rest, 5000, seed + index)]
        labelled = synthetic.generate(rest, 5000, seed + index + 1000, {hidden: 0.05})
        truth = {line: template for template, line in labelled}
        changes = compare(before, [line for _, line in labelled])
        if not any(c.kind in kinds and truth.get(c.example) == hidden for c in changes):
            missed.append(hidden)
    return missed


def false_flags(name: str, pairs: int = 20) -> Counter[str]:
    """Compare logs drawn from the same templates. Count the flags by the template to blame."""
    blame: Counter[str] = Counter()
    for seed in range(100, 100 + pairs):
        before = [line for _, line in synthetic.generate(synthetic.LOGS[name], 5000, seed)]
        labelled = synthetic.generate(synthetic.LOGS[name], 5000, seed + 500)
        truth = {line: template for template, line in labelled}
        changes = compare(before, [line for _, line in labelled])
        blame.update(truth.get(change.example, change.template) for change in changes)
    return blame


def main() -> None:
    methods = {
        "exact text": lambda lines: [" ".join(tokenize(line, mask=False)) for line in lines],
        "masks only": lambda lines: [" ".join(tokenize(line)) for line in lines],
        "Drain, no masks": lambda lines: drain(lines, mask=False),
        "Drain + masks": drain,
        "Drain + masks, 0.6": lambda lines: drain(lines, 0.6),
        "Drain + masks, 0.7": lambda lines: drain(lines, 0.7),
        "Drain + masks, 0.8": lambda lines: drain(lines, 0.8),
    }
    names = list(synthetic.LOGS)
    print("Grouping accuracy, 10,000 lines per log")
    print(f"  {'method':<22}" + "".join(f"{name:>10}" for name in names))
    for label, method in methods.items():
        print(f"  {label:<22}" + "".join(f"{score(name, method):>10.1%}" for name in names))

    print("\nHide one template before the deploy, then look for it after")
    for label, kinds in (("templates only", {"NEW"}), ("templates and words", {"NEW", "WORD"})):
        for name in names:
            missed = leave_one_out(name, kinds)
            total = len(synthetic.LOGS[name])
            print(f"  {label:<22}{name:<10} found {total - len(missed)} of {total}")
            for template in missed:
                print(f"{'':<34}missed: {template}")

    print("\nFlags raised in 20 pairs of logs with no change")
    for name in names:
        blame = false_flags(name)
        print(f"  {name:<10}{blame.total():>4}  {dict(blame)}")


if __name__ == "__main__":
    main()
