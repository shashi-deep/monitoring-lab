"""Group log lines into templates, and flag what changed after a deploy.

    python miner.py templates app.log
    python miner.py compare before.log after.log

The grouping is the Drain algorithm (He, Zhu, Zheng and Lyu, ICWS 2017).
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

WILDCARD = "<*>"
LEVEL = r"(?:TRACE|DEBUG|INFO|NOTICE|WARN|WARNING|ERROR|CRITICAL|FATAL)"
HEADER = re.compile(rf"^\d{{4}}-\d\d-\d\d[T ]\S+\s+(?:{LEVEL}\s+)?")
MASKS = [
    (re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.I), "<UUID>"),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b"), "<IP>"),
    # Hex ids share a mask with numbers: some hex ids happen to contain only digits.
    (re.compile(r"\b(?=[a-f]*\d)[0-9a-f]{7,}\b"), "<NUM>"),
    (re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?(?=(?:ms|s|m|h|%|[KMG]i?B)?\b)"), "<NUM>"),
]
MAX_CHILDREN = 100
FEW_WORDS = 5  # a position with at most this many different words is watched for new ones
ENOUGH_LINES = 20  # and only if the group had this many lines before the deploy


def tokenize(line: str, mask: bool = True) -> list[str]:
    message = HEADER.sub("", line.strip())
    if mask:
        for pattern, name in MASKS:
            message = pattern.sub(name, message)
    return message.split()


@dataclass(eq=False)
class Group:
    tokens: list[str]

    @property
    def template(self) -> str:
        return " ".join(self.tokens)


@dataclass
class Node:
    children: dict[str, Node] = field(default_factory=dict)
    groups: list[Group] = field(default_factory=list)


class Miner:
    """A tree with fixed depth: message length, then the first token, then the groups.

    `threshold` is the share of tokens that must be equal for a line to join a group.
    """

    def __init__(self, threshold: float = 0.4) -> None:
        self.threshold = threshold
        self.lengths: dict[int, Node] = {}

    def add(self, tokens: list[str]) -> Group:
        """Return the group these tokens belong to, creating or generalising it if needed."""
        node = self.lengths.setdefault(len(tokens), Node())
        group = self.search(node, tokens)
        if group is None:
            group = Group(tokens)
            self.leaf_for_new_group(node, tokens).groups.append(group)
        elif group.tokens != tokens:
            pairs = zip(group.tokens, tokens, strict=True)
            group.tokens = [old if old == new else WILDCARD for old, new in pairs]
        return group

    def search(self, node: Node, tokens: list[str]) -> Group | None:
        if len(tokens) > 1:
            node = node.children.get(tokens[0]) or node.children.get(WILDCARD) or Node()
        scored = [(self.similarity(group.tokens, tokens), group) for group in node.groups]
        score, best = max(scored, key=lambda pair: pair[0], default=((-1.0, 0), None))
        return best if score[0] >= self.threshold else None

    def leaf_for_new_group(self, node: Node, tokens: list[str]) -> Node:
        if len(tokens) < 2:
            return node
        first = tokens[0]
        if first not in node.children:
            named = len(node.children) - (WILDCARD in node.children)
            if any(char.isdigit() for char in first) or named >= MAX_CHILDREN - 1:
                first = WILDCARD  # looks like a parameter, or this level is full
        return node.children.setdefault(first, Node())

    @staticmethod
    def similarity(template: list[str], tokens: list[str]) -> tuple[float, int]:
        """The share of equal tokens. Ties go to the template with more wildcards."""
        if not template:
            return 1.0, 0
        equal = sum(a == b != WILDCARD for a, b in zip(template, tokens, strict=True))
        return equal / len(template), template.count(WILDCARD)


@dataclass
class Change:
    kind: str  # NEW, WORD, SPIKE or GONE
    before: int
    after: int
    template: str
    example: str
    word: str = ""


def compare(before: Iterable[str], after: Iterable[str], threshold: float = 0.4) -> list[Change]:
    """Mine both logs with one miner and report what the second log has that the first did not."""
    miner = Miner(threshold)
    old: Counter[Group] = Counter()
    new: Counter[Group] = Counter()
    words: dict[tuple[Group, int], set[str]] = defaultdict(set)
    new_words: Counter[tuple[Group, int, str]] = Counter()
    examples: dict[object, str] = {}

    for line in filter(str.strip, before):
        tokens = tokenize(line)
        group = miner.add(tokens)
        old[group] += 1
        for position, word in enumerate(tokens):
            if len(words[group, position]) <= FEW_WORDS:
                words[group, position].add(word)
    for line in filter(str.strip, after):
        tokens = tokenize(line)
        group = miner.add(tokens)
        new[group] += 1
        examples.setdefault(group, line.strip())
        for position, word in enumerate(tokens):
            known = words.get((group, position), set())
            if old[group] >= ENOUGH_LINES and len(known) <= FEW_WORDS and word not in known:
                new_words[group, position, word] += 1
                examples.setdefault((group, position, word), line.strip())

    share_after = new.total() / max(1, old.total() + new.total())
    changes = [
        Change("WORD", 0, count, key[0].template, examples[key], key[2])
        for key, count in new_words.items()
    ]
    for group in old | new:
        if kind := classify(old[group], new[group], share_after):
            example = examples.get(group, "")
            changes.append(Change(kind, old[group], new[group], group.template, example))
    order = ["NEW", "WORD", "SPIKE", "GONE"]
    return sorted(changes, key=lambda c: (order.index(c.kind), -abs(c.after - c.before)))


def classify(before: int, after: int, share_after: float, z: float = 4, ratio: float = 3):
    """Compare a group's split between the two logs with the split of all lines.

    Using shares, not raw counts, means that twice the traffic is not a spike.
    """
    if before == 0:
        return "NEW"
    total = before + after
    expected = total * share_after
    score = (after - expected) / math.sqrt(max(expected * (1 - share_after), 1e-9))
    growth = (after / before) * (1 - share_after) / share_after if share_after else 0
    if score > z and growth >= ratio:
        return "SPIKE"
    if after == 0 and score < -z:
        return "GONE"
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--threshold", type=float, default=0.4, help="default: %(default)s")
    commands = parser.add_subparsers(dest="command", required=True)
    show = commands.add_parser("templates", help="list the templates in one log")
    show.add_argument("log", type=Path)
    diff = commands.add_parser("compare", help="list new, spiking and missing templates")
    diff.add_argument("before", type=Path)
    diff.add_argument("after", type=Path)
    args = parser.parse_args(argv)

    def lines(path: Path) -> list[str]:
        return path.read_text("utf-8", errors="replace").splitlines()

    if args.command == "templates":
        miner = Miner(args.threshold)
        sizes = Counter(miner.add(tokenize(line)) for line in lines(args.log) if line.strip())
        for group, size in sizes.most_common():
            print(f"{size:>7}  {group.template}")
        return 0
    after = lines(args.after)
    if not any(map(str.strip, after)):  # every message is gone, and no shares can be compared
        parser.error(f"{args.after} has no log lines")
    changes = compare(lines(args.before), after, args.threshold)
    print("\n".join(map(describe, changes)) or "nothing new")
    return 1 if changes else 0


def describe(change: Change) -> str:
    note = f"   (new word: {change.word!r})" if change.word else ""
    return f"{change.kind:<6}{change.before:>6} -> {change.after:<6} {change.template}{note}"


if __name__ == "__main__":
    sys.exit(main())
