# 06 Log pattern miner

A command-line tool that shows what is new in the logs after a deploy. Raw lines are hard to compare, because almost
every line contains a different number or name. The tool groups lines into templates, then compares the log from before
the deploy with the log from after it.

The grouping is the Drain algorithm by He, Zhu, Zheng and Lyu
([ICWS 2017](https://pinjiahe.github.io/files/pdf/research/ICWS17.pdf)), implemented here in Python. A test checks that
it gives the same groups and templates as the [Drain3](https://github.com/logpai/Drain3) library.

## Run it

```
uv run python 06-log-pattern-miner/demo.py
uv run python 06-log-pattern-miner/miner.py compare before.log after.log
uv run python 06-log-pattern-miner/miner.py templates app.log
uv run python 06-log-pattern-miner/measure.py       # the numbers below, about 30 seconds
uv run pytest 06-log-pattern-miner
```

`compare` exits with 0 if nothing is new, 1 if something changed, and 2 if the second log is empty.

In the demo the traffic doubles and the deploy changes four things. All four are found, and the doubled traffic is not
reported as a spike:

```
before: 5000 lines, after: 10000 lines (twice the traffic)

NEW        0 -> 51     Stock service returned status <NUM> for item <*>
WORD       0 -> 147    Payment <*> for order <NUM>   (new word: 'rejected')
SPIKE    101 -> 1286   Gateway timeout after <NUM>ms
GONE      77 -> 0      Config reloaded
```

## Grouping accuracy

Measured on two synthetic logs with 20 templates each. A line counts only if its group holds exactly the lines of its
true template, the definition used by [Zhu et al.](https://arxiv.org/abs/1811.03509):

| Method | shop | platform |
| --- | --- | --- |
| Exact text | 1.5% | 0.0% |
| Masks only (numbers, ids, addresses) | 31.2% | 57.1% |
| Drain, no masks | 74.4% | 76.4% |
| **Drain with masks, threshold 0.4 (default)** | **71.3%** | **76.4%** |
| Threshold 0.6 | 71.3% | 82.1% |
| Threshold 0.7 | 32.3% | 98.2% |
| Threshold 0.8 | 27.6% | 96.3% |

With the default, about a quarter of the lines are in a wrong group, and no single threshold is best for both logs. The
errors have these causes:

- Opposite messages merge. "Payment accepted" and "Payment rejected" differ in one word out of five.
- Lists of words split. Drain groups by length first, so two items and three items never meet.
- A name as the first word splits. "asha added lamp to cart" gets one group for each user.

## Finding what is new

The first error matters most here, because a new failure message can hide in the template of the success message. To
measure it, each of the 40 templates was removed from the log before the deploy, one at a time, and the comparison was
checked for it afterwards:

| Check | shop | platform |
| --- | --- | --- |
| New templates only | 14 of 20 | 16 of 20 |
| New templates and new words | 20 of 20 | 20 of 20 |

The check for new words is not part of Drain. If a position in a template has had at most 5 different words, a new word
there is reported as `WORD`. This adds false reports. In 20 pairs of logs with no change, there were 6 for `shop` and 41
for `platform`. All of them came from the one message in each log that ends with a list of words.

A `SPIKE` needs three times its earlier share of all lines, and a change of more than 4 standard deviations. `GONE` needs
the same size of change and no lines left at all.

## Limits

- The logs and the tool have the same author, so accuracy on real logs will differ.
  [Loghub](https://github.com/logpai/loghub) has real ones.
- Each line is one message, so a stack trace becomes many. Everything is kept in memory.
- Only a leading ISO timestamp and level are removed. Edit `HEADER` for other formats.
- A slow rise over many deploys stays below the spike limit each time.
