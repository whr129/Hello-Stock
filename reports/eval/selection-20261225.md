# Hello Stock ranking and reliability review

25 December 2026 · [Defect fixes](https://github.com/whr129/Hello-Stock/pull/40) · [Replay instructions](../../docs/v2-replay.md#prospective-audit)

**Adopt eligibility-first selection. Keep the expected materiality formula and leave delivery and spending decisions with the operator.** A valid issuer release can now outrank a newer unqualified mention even when scoring is disabled. The tests below separate this change from the question of which model or formula helps readers.

![Qualifying slots and holdout proxy precision](selection-20261225.svg)

## Does selection respect eligibility?

I ran the same [probe](../../tests/evaluation/selection_probe.py) against the old and new production aggregation functions. Six synthetic issuers have equal source counts and distinct observation times. Two releases qualify, four do not, and all scores are missing. Enumerating every placement of the two eligible items gives 15 arrangements. The new version serves both every time. A date, issuer order or missing score cannot create materiality.

| Production selection | Eligible first positions | Eligible top-two slots | Share |
| --- | ---: | ---: | ---: |
| v2 at [09874da](https://github.com/whr129/Hello-Stock/commit/09874da86cbd252c7ee631f05047ddb07024f777) | 5/15 | 10/30 | 33.3% |
| v3 | 15/15 | 30/30 | 100.0% |

This measures a deterministic priority rule under controlled conditions. It says nothing about the quality of the upstream eligibility rules. Under v3, a changed evidence payload also invalidates a prior assessment for new projections. Historical snapshots retain their original versions.

## Can the evaluation detect a bad ranking?

The [reversal test](../../tests/unit/test_v2_replay.py) puts one useful, critical event among six companies. Opposite rankings both scored 1/6 at the former depth of ten. The new evaluation follows the company's primary event into one of the two slots actually featured per industry.

| Position of the useful event | Precision at 1 | Precision at 2 | nDCG at 2 | Critical misses |
| --- | ---: | ---: | ---: | ---: |
| First | 100% | 50% | 1.000 | 0 |
| Second | 0% | 50% | 0.631 | 0 |
| Sixth | 0% | 0% | 0.000 | 1 |

Binary normalized discounted cumulative gain (nDCG) gives less weight to the second slot. Repeated events earn credit once. Unshown secondary stories earn none. Empty lists and missing sessions remain in the all-cutoff audit. The review pool includes active changes even if all methods missed them. Unknown critical coverage stays unknown.

## What do archived decisions suggest?

The [offline diagnostic](../../src/news_agent/evaluation/ranking_proxy.py) validates 60 input digests, synthetic case IDs, model and prompt identities, archived decisions and raw responses. These are Jev alert examples from two existing archives. An expected daily-report or immediate-alert route serves as a **proxy** for usefulness. An immediate-alert label serves as an urgency check. Each case fills one slot, including macro cases. These artificial groups cannot estimate production reader satisfaction or the research model's accuracy.

For the fixed groups, sort case IDs by SHA-256 within each split, then take disjoint groups of six. Use the same order for ties. The development split has 36 cases, 24 proxy-useful and 12 urgent. The holdout has 24 cases, 16 proxy-useful and 8 urgent. Expected level uses P(1) + 2P(2) + 3P(3) from the same archived, rounded distribution as the alternative.

| Split | Ranking method | Useful at 1 | Useful at 2 | nDCG at 2 | Urgent found | All-subset precision at 2 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Development | Primary source | 4/6 | 9/12 | 0.731 | 4/12 | 82.7% |
| Development | Earnings title | 4/6 | 8/12 | 0.731 | 3/12 | 68.6% |
| Development | Expected level | 5/6 | 11/12 | 0.938 | 8/12 | 97.7% |
| Development | P(2) + P(3) | 5/6 | 8/12 | 0.704 | 8/12 | 84.1% |
| Holdout | Primary source | 3/4 | 6/8 | 0.750 | 3/8 | 80.0% |
| Holdout | Earnings title | 3/4 | 5/8 | 0.653 | 2/8 | 66.7% |
| Holdout | Expected level | 4/4 | 8/8 | 1.000 | 5/8 | 99.2% |
| Holdout | P(2) + P(3) | 4/4 | 6/8 | 0.807 | 5/8 | 89.9% |

**Three urgent cases still fell outside the two slots.** For expected level these concerned a terminated customer agreement, a cash flow restatement and a strike settlement. The four holdout groups could fit at most five urgent cases because several occurred together. A short ranked report cannot replace independent alert handling.

There was only one earnings-title match in development and none in the holdout. The fixed holdout earnings result is entirely tie order. The last column averages ties uniformly and counts every possible group of six within that split. A case appears in a top-two slot if zero or one higher-ranked cases join it. Counting those combinations gives an exact mean over 1,947,792 development and 134,596 holdout subsets. They reuse the same 60 examples and provide no additional independent observations.

The [earlier price study](v2-evaluation-20261224.md#compare-the-score-against-simple-alternatives) reported one-session QQQ-relative rank correlations of 0.315 for expected level, 0.401 for upper-level probability and 0.392 for an earnings tag across 63 pairs. Those previously published figures address a different question. The private price inputs were not reanalyzed here. A prospective blinded comparison is still required before changing the formula.

## Verification and reproduction

| Check | Result |
| --- | --- |
| Original review reproductions on a separate disposable database | 16 failing before, 16 passing after both changes |
| Full Python 3.12 suite, PostgreSQL 16 with pgvector | 728 passed, one opt-in live source check skipped |
| Database and static checks | Fresh migration, round trip, Ruff, dependency and whitespace checks passed |
| Offline command and reply probes | 12/12 bounded command responses, 13/13 programmatic reply checks |
| Simulated Telegram delivery | Seven cycles, 14 confirmed chunks, eight pinned lookups, zero duplicate sends. An ambiguous timeout remained unresolved |
| Memory and assessment clocks | Eight post-forget listings returned zero copies. The last of 26 simulated claims retained its full 120-second lease |

From a checkout with development dependencies, run the following offline commands. The first comparison reads the previous source from Git into a new temporary directory.

~~~bash
old=$(mktemp -d)
git archive 09874da src/news_agent | tar -x -C "$old"
PYTHONPATH="$old/src" .venv/bin/python tests/evaluation/selection_probe.py
PYTHONPATH=src .venv/bin/python tests/evaluation/selection_probe.py
PYTHONPATH=src .venv/bin/python -m news_agent.evaluation.ranking_proxy
PYTHONPATH=src .venv/bin/pytest tests/unit/test_v2_replay*.py tests/unit/test_ranking_proxy.py
~~~

Follow the [test guide](../../tests/README.md) for the disposable database and the [benchmark protocol](../../docs/v2-benchmark.md) for the next 20 scheduled sessions, archive coverage audit, four blinded weeks and seven reviewed delivery cycles. No live feed audit, Telegram delivery, paid model call, production restore or deployment was performed for this report.
