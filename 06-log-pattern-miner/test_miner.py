import random

import measure
import miner
import pytest
import synthetic
from drain3.drain import Drain
from miner import Miner, compare, tokenize


def lines(templates, count, seed, weights=None):
    return [line for _, line in synthetic.generate(templates, count, seed, weights)]


def assert_same_groups_as_drain3(messages):
    ours, reference = Miner(), Drain(depth=4, sim_th=0.4, max_children=100)
    pairs = set()
    for tokens in messages:
        cluster, _ = reference.add_log_message(" ".join(tokens))
        pairs.add((ours.add(tokens), cluster.cluster_id))
    assert len(pairs) == len({a for a, _ in pairs}) == len({b for _, b in pairs})
    for group, cluster_id in pairs:
        assert group.template == reference.id_to_cluster[cluster_id].get_template()


@pytest.mark.parametrize("name", synthetic.LOGS)
@pytest.mark.parametrize("mask", [True, False])
def test_same_groups_and_templates_as_the_drain3_library(name, mask):
    assert_same_groups_as_drain3(
        tokenize(line, mask) for line in lines(synthetic.LOGS[name], 5000, seed=21)
    )


def test_same_groups_as_drain3_on_random_words():
    """Many different first words, some with digits, to fill the first level of the tree."""
    rng = random.Random(5)
    first = [f"w{chr(97 + i % 26)}{chr(97 + i // 26)}" for i in range(150)] + ["n1", "n2", "n3"]
    rest = ["a", "b", "c", "d"]
    assert_same_groups_as_drain3(
        [rng.choice(first), *rng.choices(rest, k=rng.randrange(0, 6))] for _ in range(5000)
    )


def test_accuracy_matches_the_example_in_the_paper():
    assert measure.grouping_accuracy(["E1", "E2", "E2"], ["E1", "E4", "E5"]) == pytest.approx(1 / 3)
    assert measure.grouping_accuracy(["E1", "E2", "E2"], ["x", "y", "y"]) == 1


def test_grouping_accuracy_has_not_dropped():
    assert measure.score("shop", measure.drain) > 0.70
    assert measure.score("platform", measure.drain) > 0.75


def test_new_message_that_drain_merges_into_an_old_one():
    rejected = "Payment rejected for order {num}"
    known = [template for template in synthetic.SHOP if template != rejected]
    before, after = lines(known, 3000, 1), lines(known, 3000, 2, {rejected: 0.05})
    changes = compare(before, after)
    assert not any("rejected" in change.example for change in changes if change.kind == "NEW")
    assert "rejected" in {change.word for change in changes if change.kind == "WORD"}


def test_more_traffic_is_not_a_spike_but_a_larger_share_is():
    templates = ["Cache hit ratio {pct}", "Gateway timeout after {ms}"]
    before = lines(templates, 1000, 1, {templates[1]: 0.05})
    assert compare(before, lines(templates, 5000, 2, {templates[1]: 0.05})) == []
    changes = compare(before, lines(templates, 1000, 2, {templates[1]: 0.5}))
    assert [(change.kind, change.template) for change in changes] == [
        ("SPIKE", "Gateway timeout after <NUM>ms")
    ]


def test_missing_message_is_reported():
    before = lines(["Backup finished", "Cache hit ratio {pct}"], 1000, 1)
    changes = compare(before, lines(["Cache hit ratio {pct}"], 1000, 2))
    assert [(change.kind, change.template) for change in changes] == [("GONE", "Backup finished")]


@pytest.mark.parametrize(
    ("line", "masked"),
    [
        ("Session 0a1b2c3d4e5f closed", "Session <NUM> closed"),
        ("Session 719612609334 closed", "Session <NUM> closed"),  # hex id with digits only
        ("took 12.5ms at 90%", "took <NUM>ms at <NUM>%"),
        ("from 10.0.0.7:5432", "from <IP>"),
        ("v1.2.3 feedface deadbeef", "v1.2.3 feedface deadbeef"),
        ("2026-01-05T10:00:00Z ERROR lost 3 rows", "lost <NUM> rows"),
        ("2026-01-05T10:00:00Z GET /cart 200", "GET /cart <NUM>"),  # no level in this format
    ],
)
def test_masks(line, masked):
    assert " ".join(tokenize(line)) == masked


def test_command_line(tmp_path, capsys):
    before, after = tmp_path / "before.log", tmp_path / "after.log"
    before.write_text("\n".join(lines(synthetic.SHOP, 500, 1)))
    after.write_text(before.read_text() + "\n2026-01-05T10:00:00Z ERROR Disk full on /var\n\n")
    assert miner.main(["compare", str(before), str(before)]) == 0
    assert miner.main(["compare", str(before), str(after)]) == 1
    assert "NEW        0 -> 1      Disk full on /var" in capsys.readouterr().out
    assert miner.main(["templates", str(before)]) == 0


def test_an_empty_log_is_an_error_and_not_nothing_new(tmp_path, capsys):
    full, empty = tmp_path / "full.log", tmp_path / "empty.log"
    full.write_text("\n".join(lines(synthetic.SHOP, 100, 1)))
    empty.write_text("\n")
    with pytest.raises(SystemExit) as stopped:
        miner.main(["compare", str(full), str(empty)])
    assert stopped.value.code == 2
    assert "has no log lines" in capsys.readouterr().err
