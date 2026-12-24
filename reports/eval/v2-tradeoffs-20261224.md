# V2 evaluation · decisions and tradeoffs

24 December 2026 · [Measured results](v2-evaluation-20261224.md) · [Benchmark procedure](../../docs/v2-benchmark.md)

## Decisions that change behavior

| Trial | Before | After | Decision and cost |
| --- | --- | --- | --- |
| Supervisor command dispatch | 7/12 functionally correct. The harness lost the route and execution identifiers | 12/12 after restoring the route and approved context | Forward only the fields needed by command handlers. Profiles with memory disabled must still omit identity and messages. Regression tests verify denied capabilities |
| Missing memory ID | The judge rejected a bare usage string even after routing was repaired | Explicitly confirm no deletion and explain how to obtain an ID. Judge rose from 11/12 to 12/12 | Keep the additional sentence. No deletion or memory policy change |
| Issuer page text | Ten Teradyne earnings pages supplied only a dateline. Mean E was 0.125 | Read the list following the dateline. Mean E reached 1.814 on the same ten pages, still zero at or above 2 | Extract opening results lists, skip repeated headings and ignore script and style content. Restrict to approved release pages. A changed extract can create a new revision |
| Repeated headline and structured summaries | One KLA opening repeated the title. Intel results used a summary followed by bullets | Revised 14 paired excerpts across ten TER, three AMD and one KLAC. Twelve Intel results pages were also readable | Use the revised text before joining prices. Intel has no paid before/after comparison. A better excerpt does not establish score accuracy |

## Decisions that change measurement

| Trial | Result | Decision |
| --- | --- | --- |
| Judge calibration | 10/13 initial passes. An unverified but correctly reproduced link was treated as broken. A theme fixture contained unrelated event data | Preserve the distinction between a stored link and a verified link. Remove unrelated fixture fields. Final 13/13 with both bad controls rejected |
| Judge veto | A good numerical score could overwrite a negative model verdict | Require the verdict and every critical dimension. Fail the live command on an incomplete batch or accepted bad control. No automatic retry or offline fallback |
| Host alert cutoff | Evaluator used 0.85 while application default and VPS used 0.70. Development urgent recall was 9/12 at 0.85 | Read the 0.70 default from the delivery policy. Keep the separate 0.85 confidence diagnostic. The operating threshold is unchanged |
| RSS access | An earlier VPS poll reached 35/36. A repeat and the comparative VPS probe reached 36/36. Five Nasdaq feeds denied Mac access | Retain the sources. Track missing polls from the actual deployment network. Do not hide external failures by weakening the test |
| Price alignment | Six extra releases shared a ticker and next open. Twelve releases lacked times | Give each pair one vote. Take the maximum for each scoring rule separately. Exclude date-only releases from overnight attribution and compare exact times separately |
| Ranking ties | Floating-point sums created one extra unique E value in each period | Round E and T to ten decimals before average ranks. QQQ holdout E changed from 0.31545 to 0.31524. Exclude overnight attribution if any grouped release lacks a qualifying timestamp |

### Alert threshold sensitivity

Reused identical classifier outputs for all five settings. The 84 inputs contained 28 urgent cases. All 56 non-urgent cases avoided immediate escalation in every simulation.

| Minimum confidence | Detected | Missed | Recall | False urgent |
| ---: | ---: | ---: | ---: | ---: |
| **0.70** | **28** | **0** | **100%** | **0** |
| 0.75 | 28 | 0 | 100% | 0 |
| 0.80 | 25 | 3 | 89.3% | 0 |
| 0.85 | 24 | 4 | 85.7% | 0 |
| 0.90 | 18 | 10 | 64.3% | 0 |

At 0.85 the losses were a guidance increase (0.77), macro emergency (0.76), material correction (0.77) and dilution (0.83). The first three were in development, where the 80% recall gate failed. All corpora passed at 0.70. There was no demonstrated precision gain for raising the floor. Real traffic prevalence and provider confidence drift remain unknown.

## Ranking formulas and parameters

Let `p0 … p3` be the model probabilities for the four materiality levels. The model estimates how important an event appears from the supplied evidence.

| Rule | Formula or parameter | Decision |
| --- | --- | --- |
| Production event | `E = p1 + 2p2 + 3p3`. Missing remains null | Keep the 0–3 level scale. Separate confidence and urgency from importance |
| Evaluation alternative | `T = p2 + p3` | Compare on the same stored probabilities without extra provider calls. This is not the probability of an observed market move |
| Free baseline | `1` for earnings, `0` otherwise | Retain. Its QQQ one-day holdout correlation of 0.392 nearly matched T at 0.401 |
| Company | Maximum active direct E, with source diversity and recency as tie-breakers | Keep one issuer per company. A repeat story cannot increase the maximum unless its evidence changes the assessment |
| Industry | Count of checked companies with E ≥ 2 divided by all checked companies, with complete coverage and at least five members | Keep the cutoff and coverage gate. Only one industry was sampled |
| Outcome | `abs((stock close / stock open − 1) − (benchmark close / benchmark open − 1))` | Use QQQ first and SOXX as sensitivity. Lag 15 minutes, start strictly after cutoff, close at session 1 or 5. Keep prior close to open separate |

### Exploratory threshold sweep

Mean one-session absolute move relative to QQQ. The selected and remaining groups use the same period and benchmark. These exploratory slices were added after inspecting the aggregate results.

| Rule | 2024–25 selected / 123 | Selected vs rest | 2026 selected / 63 | Selected vs rest |
| --- | ---: | ---: | ---: | ---: |
| E ≥ 1.50 | 35 | 2.69% vs 1.50% | 21 | 4.42% vs 2.05% |
| E ≥ 1.75 | 22 | 2.45% vs 1.70% | 16 | 4.29% vs 2.35% |
| **E ≥ 2.00** | **11** | **3.15% vs 1.71%** | **6** | **4.02% vs 2.72%** |
| T ≥ 0.50 | 36 | 2.66% vs 1.50% | 21 | 4.42% vs 2.05% |

Lowering E to 1.50 would select 3.5 times as many held-out events. A larger average move does not tell us which of those extra events a reader would find useful. T improved QQQ one-day ranking, but development uncertainty included zero, the alternative benchmark was inconclusive and the within-type signal was weak. The one-day QQQ advantage shrank from 0.086 to 0.053 at five sessions.

**Decision** Keep T in the offline evaluator. Preserve E, the industry floor, existing cooldowns, the live alert threshold and the $0 scheduled budget. Do not optimize ticker weights on 4–12 holdout events per company. Require prospective evidence and explicit review before changing policy.

## Reproduction record

Development covers 2024–25. The time split is 1 January 2026. One thousand paired weekly draws use seed 42. A frozen input set can reproduce the statistics without paying for fresh decisions.

| Artifact | SHA-256 |
| --- | --- |
| Original protocol before the price join | `ae6b3a5f16358336c5a45893e77b1c9e433bf29db395fe40200a403d3ad8e94d` |
| Assessed releases | `e553151366f794be03b03295221ce5580f43d635933f5d2d6a1058868c9eaa51` |
| Adjusted prices | `8e7b0ffc6676d170f7c9aab938ee80ddbf1aab26e995456e13c07fb781ff03c6` |
| Exchange sessions | `417e89ea6c06136bb8d56cdeca8b86a45d7dad0e429e85916f122817e476c655` |

Raw excerpts, prices and synthetic outputs stay outside Git. Store future trials separately with the date, proposed change, development result, fresh holdout, cost, rejected alternatives and release decision.
