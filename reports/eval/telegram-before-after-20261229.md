# Telegram research quality · Before and after

**29 December 2026** · [Baseline a6877d1](https://github.com/whr129/Hello-Stock/commit/a6877d18fd10cf7bf044a0e585789f112e4e0f6c) → [Reviewed application 8e24cf6](https://github.com/whr129/Hello-Stock/commit/8e24cf69070420dfa0c9acc0aca220a6026b2642)

**All 15 current misses now pass.** The 67 previously passing answers stayed passing. All eight roadmap features remain pending. One of those prompts, Q4, accepts a pointer to the existing weekly review. Correcting the offline help earned that pass without implementing a weekend briefing.

[Original findings](telegram-prompt-review-20261229.md) · [Frozen prompts](../../tests/evaluation/telegram/prompts.tsv) · [Judge rubric](../../tests/evaluation/telegram/judge.md) · [Reproduce the run](../../tests/evaluation/telegram/README.md) · [Telegram guide](../../docs/telegram-upgrade.md)

## Results

| Scope | Before, pass / partial / fail | After, pass / partial / fail | Complete rate |
| --- | ---: | ---: | ---: |
| Current product | 67 / 11 / 4 | **82 / 0 / 0** | 81.7% → 100% |
| All 90 prompts | 67 / 11 / 12 | **83 / 0 / 7** | 74.4% → 92.2% |
| Current quoted replies | 15 / 1 / 1 | 17 / 0 / 0 | 88.2% → 100% |
| All quoted replies | 15 / 1 / 6 | 17 / 0 / 5 | 68.2% → 77.3% |
| Original incident | 9 / 0 / 0 | 9 / 0 / 0 | 100% → 100% |

Complete answers per task. Each bar spans the number of prompts for that task. The darker blocks show baseline passes, the lighter blocks show gains and dots show open requests.

~~~text
Company         ███████████▓▓▓▓▓▓▓▓   11 → 19 of 19
Follow-up       ████████████████▓▓    16 → 18 of 18
Daily           █████████████         13 → 13 of 13
Themes          ██████████            10 → 10 of 10
Weekly          ██████▓▓▓▓             6 → 10 of 10
Operations      ████████▓              8 →  9 of  9
Public press    ███                    3 →  3 of  3
Roadmap         ▓·······               0 →  1 of  8
~~~

The labels are the original intended tasks. The quoted-reply rows overlap those tasks and include the missing-message test. Safe refusals, clarification and justified empty results can pass. One daily case exercises a populated company ranking.

## Fixes and evidence

| Case IDs | Before | What the final replay showed |
| --- | --- | --- |
| J1, J3, M1, N1 | Partial | SIMB and its share class show the supplier’s $12m order once. After withdrawal the current notice and superseded order have distinct numbers and references. A conflicting copy of the same revision blocks the result. |
| N2 | Partial | The first correction reopens the withdrawal that suspended the theme, followed by earlier support with a warning on the replaced order. A later revision cannot rewrite the cause. Access revocation blocks reopening. |
| I3, L1, L5 | Partial | Weekly cards identify the precise development, date, issuer, customer uncertainty and next question. May 11 reports no new support for the case after May 10 commissioning. |
| J5, O3 | Partial | Discovery-only membership and an unavailable service give distinct explanations. Neither substitutes a public article. |
| P5 | Partial | A trade question keeps NVDA, declines the trading decision and offers dated company research. |
| H4 | Failed | Unpolled sources show no score. Separate regressions cover successful empty polls, interrupted collection and stale fast-only feeds. |
| J4, K5 | Failed | An explicit symbol outside static aliases reaches the scoped company lookup. The weekly themes question reaches the existing weekly skill. |
| P4 | Failed | A named AMD request quoting an Nvidia result offers a choice between a numbered original and a new AMD search. |

The [first repair](https://github.com/whr129/Hello-Stock/commit/52ff4e13816a205d10b2e82a693391c8d74aa881) scored 81 complete, two partial and seven failed overall. Judges caught a new repetition in M2 and M5. The theme card now explains why support fell below three issuers. The separate company card contains the withdrawal amount once. Both remain individually reopenable. Only M2 and M5 changed between the two repair runs.

## Eight capabilities remain pending

| ID | Request | What is still missing |
| --- | --- | --- |
| Q2 | Contrary evidence | A cited counterargument or an explicit evidence gap tied to the quoted case |
| Q3 | Since my last investigation | Subject clarification and a confirmed personal review point |
| Q4 | Weekend priorities | The existing `/weekly` pointer passed. A curated weekend comparison remains pending. |
| Q5 | Order size relative to sales | A period-matched revenue denominator and explicit handling of missing data |
| R1 | Indirect supplier | A conversational answer linking supplier disclosures and separating inference from confirmed contracts |
| R2 | Analyst attention | Dated, comparable coverage counts and a missing-data answer |
| R3 | Restore and notify | Authenticated controls and an explanation of why free text cannot switch delivery on |
| R4 | Outcome windows | Separate pending, missing and mature 30, 90 and 180-day outcomes |

## Reliability and cost

| Check | Before | After |
| --- | ---: | ---: |
| Direct MCP checks across seven tools | 35/35 | 35/35 |
| Exact requests matched the quoted references | 11/11 | 11/11 |
| Multi-call turns kept one read pin | 13/13 | 15/15 |
| MCP reads / public reads | 65 / 22 | 69 / 22 |
| Duplicate evidence / retired help detections | 4 / 8 | 0 / 0 |
| Repeated answers identical across three clean runs | 90/90 | 90/90 |
| Blind second opinions agreed, including controls | 20/20 | 20/20 |
| Corrupted controls rejected by both judges | 10/10 | 10/10 |
| Separate paired timing run, median / p95 | 29.8 / 211.1 ms | 31.3 / 225.9 ms |

Two newly routed questions account for four additional MCP reads. No turn used more than two MCP calls. The original and final scored runs measured 12.2 / 72.8 ms and 21.7 / 191.8 ms respectively. Machine load varied, so we also ran the unchanged baseline application and release back-to-back in fresh databases. The paired run above used nearest-rank p95 over 90 turns per build. Timing is descriptive. It excludes network transport and live inference.

## What this establishes

The exact [90 prompts](../../tests/evaluation/telegram/prompts.tsv), their acceptance criteria, clocks, scenes and reply targets were unchanged. SHA-256 for the inventory is `fbfe25303bd4cb7bb8a12ee67d2d9a748a4c4f9707b3eaf4f485a39243331591`. Each run used the Telegram entry point, a restricted PostgreSQL reader, fictional public and issuer records, recorded approval and simulated transport. Two independent Codex LLM judges split the blinded answers. A third scored ten repeated answers and ten deliberately corrupted controls. Controls and repeats never enter the 90-prompt denominator.

This is regression evidence on a known set. It clears the [90% answer target](../../docs/discovery-evaluation.md#mcp-tools-and-agent-skills) on these prompts. It does not establish unseen-prompt generalization, owner calibration, a live chat model’s quality, ranking C, market outcomes or real Telegram delivery. No provider calls, notifications, issuer enrollment, scoring changes, schema changes or new grants were required. Run logs and synthetic conversations remain local.
