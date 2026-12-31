# Experiments and the final scope

Hello Stock ends active development as a personal evidence digest. It collects dated
sources, preserves revisions, groups related coverage and offers exploratory topic
suggestions through Telegram and a read-only MCP service. PostgreSQL and pgvector
remain useful infrastructure. Automated investment discovery did not demonstrate
enough additional value to justify its growing complexity.

## How the requirements changed

The March 2026 idea was a daily assistant that could surface emerging investment
themes early. The [retained history](https://github.com/whr129/Hello-Stock/commit/130c4e9)
begins on April 30. The March goal comes from the project retrospective.

| Period | Recorded direction | Evidence |
| --- | --- | --- |
| April–May | Telegram, scheduled news, memory and runtime inspection grew into source-backed market research. | [Initial implementation](https://github.com/whr129/Hello-Stock/commit/0ae3b01), [evidence links](https://github.com/whr129/Hello-Stock/commit/0a7c805) |
| July–September | Improve evidence quality, company search, general questions, deployment and operational reliability. | [Research quality](https://github.com/whr129/Hello-Stock/commit/feeaec3), [CI and containers](https://github.com/whr129/Hello-Stock/commit/19e4ae2) |
| November | Test low-cost model decisions for interruption-worthy alerts. | [Decisions integration](https://github.com/whr129/Hello-Stock/commit/c598988), [migration evaluation](../reports/eval/openai_decisions_migration_20261124.md) |
| December | Persist event evidence and corrections, add MCP, then pursue emerging themes, company exposure and continuous research. | [Revision capture](https://github.com/whr129/Hello-Stock/commit/590a3d5), [MCP](https://github.com/whr129/Hello-Stock/commit/da50f6c), [opportunity plan](opportunity-discovery.md) |
| Final release | Return to a bounded digest and related-source exploration. Preserve the experiments and stop expanding automated discovery. | Decisions below |

## What each experiment earned

| Hypothesis and comparison | Measured result and limit | Decision |
| --- | --- | --- |
| Cheap Decisions judgments improve the reading queue. Compare the earlier narrow shortlist with wider candidate retrieval using the same scores. | On three then-held-out dates, useful stories selected rose from 25/105 to 58/105. Precision fell from 96.8% to 88.1%. Both policies reused the same scores. The comparison measures shortlist policy, leaving the model’s contribution unresolved. [Multiday study](../reports/eval/headline-importance-multiday-20261231.md) | **SIMPLIFY** to on-demand reading. Retain the adapter for replay. Default digest selection needs no paid scoring. |
| Better company attribution reduces wasted reading. Replay the same 1,118 headlines after filtering incidental mentions. | Incidental links fell from 28 to 21 while 224/275 useful story groups remained covered. The 963 model requests were estimated at $0.03417. These inspected dates now establish regression behavior. [Grounding study](../reports/eval/publisher-grounding-20261231.md) | **KEEP** attribution checks. Low model cost does not establish useful alerts or total operating cost. |
| Vector and hybrid retrieval find evidence missed by lexical search. | A controlled fictional packet recovered 3/4 required citations with text and 4/4 with fusion at a 768-byte passage allowance. A later local replay of 283 real titles gave 50/65 lexical and 52/65 fused hits with five candidates and 128 wordpieces. Both reached 54 at 200 wordpieces. The latter figures are closing-study aggregates, not a bundled benchmark. [Reproducible packet comparison](discovery-p1.md#offline-packet-comparison) | **SIMPLIFY** to existing pgvector with a lexical fallback. Similarity supplies candidates, never identity or company exposure. |
| Hybrid deduplication suppresses copies safely. | On 20 synthetic holdout pairs, guarded exact matching found 2/9 copies with 0/11 distinct stories hidden. Guarded MiniLM found 4/9 but hid 3/11. Repetitive earnings titles also had high similarity across different quarters. [Pairs and controls](../reports/eval/dedup-retention-20261225.md) | **KEEP** conservative grouping, timestamps and all source references. **RETIRE** similarity-only suppression. |
| Flexible extraction outperforms fixed company/action rules. | Text-derived parties and bounded model checks improved supported extraction from 21/64 to 36/64 in one inspected comparison. The final untouched ten releases yielded only 2/10. A later pipeline recovered 5/10 development positives and 0/6 separate holdout positives. Different cohorts are not interchangeable. [Grounding](../reports/eval/publisher-grounding-20261231.md), [pipeline](../reports/eval/reading-pipeline-20261231.md) | **RETIRE** automatic extraction from the default product. Rules can miss the proposal entirely, and fluent model output can still misidentify parties or transaction stage. |
| Topic clustering reveals actionable opportunities. | Fictional walkthroughs exercised linked evidence, candidate themes, inferred exposure and withdrawals. They established software behavior, without real-world discovery precision or investment outcomes. [Offline verification](../reports/eval/discovery-verification-20261228.md) | **SIMPLIFY** to exploratory related stories with dated links and distinct-source counts. Do not call these validated trends, independent events or predictions. |
| Persistent history improves research and monitoring. | Closing studies below found reliable version recovery but no demonstrated incremental material correction or earlier useful finding. | **KEEP** exact evidence history. **RETIRE** the expanding automatic monitoring program. |

### Reading selection with cached scores

A separate replay held the reading budget at two slots per day over ten dates.
Of 1,118 titles, 964 were eligible. Recency, local rules and saved Decisions
scores surfaced 11, 13 and 19 useful story-days respectively. The dates and
labels had already been inspected. This is evidence for prioritizing a fixed
queue, with no fresh holdout or demonstrated saving over general web research.
The closing replay is aggregate-only. The [recorded comparison](../tests/evaluation/importance_comparison.py)
covers the earlier shortlist experiment.

## Closing product comparison, December 31

Twenty fresh questions covered open discovery, company research, changes, watches,
quiet cases and official releases across one holiday week. Ordinary Codex web
research and Codex with collected hints each received five search/open operations
per question. Two reviewers saw randomized answers. Both agreed on a new development
in **11/20 answers in each arm**. The assisted-only success had received no matching
hint. A paired bootstrap spanned −15 to +15 percentage points. Related questions,
model reviewers and the unavailable historical search index limit interpretation.
This does not establish that either approach always wins.

A chronological replay examined 135 revisions. Of 115 comparable adjacent pairs,
41 changed wording. Daily snapshots lost at least one side of 26 edits, but none
established a material correction uniquely recovered by continuous history. Twenty
earlier versions were outside the interval, including 18 government releases.

A separate five-question replay compared saved web questions, bookmarked primary
sources and stored headlines. Web and primary checks recovered all three measurable
updates. The archive recovered at most two with external verification. Its 17
candidate receipts became six daily reviews after repeat folding and limits. One
met its explicit trigger. The other two questions could not establish historical
negatives. No live alerts or prospective results were measured.

These closing figures are a public aggregate record. Private experiment artifacts
are excluded, so they are not presented as a reproducible public benchmark. The
linked repository fixtures reproduce narrower retrieval and protocol contracts.
The [synthetic demo and MCP checks](../tests/unit/test_digest.py) fold five
fictional observations to four groups and display three links. The
[Telegram regression](../tests/regression/test_daily_digest_postgres.py) stores
three dated headlines, reopens a precise receipt, withdraws it and verifies that
the lead disappears. These checks show correct behavior. They cannot establish
that a researcher learns something valuable.

## Why stop here

General-purpose Codex with web research and scheduling covers much of the original
workflow. Our measured comparisons did not justify maintaining a second elaborate
research agent. A smaller digest remains useful for browsing a chosen corpus and
revisiting its evidence. Automatic theme approval, trade signals, paid extraction
and proactive delivery are outside the final scope.

The durable engineering contributions are append-only evidence revisions, dated
attribution, conservative copy handling, shared bounded MCP reads, private Telegram
routing, migration discipline, isolated database tests and explicit coverage gaps.
They transfer to future projects. The final release preserves them and the history
of failed hypotheses. Ending active development does not delete retained data or
automatically shut down an existing deployment.

## What stays in the repository

The active path is collection, scoped reading and a Telegram reply. The single-use
[alert proxy and its tests](../reports/eval/selection-20261225.md) were removed.
The older `discovery/` ranking and approval code, `v2/` issuer and reading jobs,
HTTP MCP services and legacy report delivery still share storage and saved
references with existing installations. They are outside the personal setup.
Their regression and permission tests stay with the code. Git history preserves
the earlier work without requiring a database reset.
