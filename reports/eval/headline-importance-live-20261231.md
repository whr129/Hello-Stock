# Which headlines deserve a closer look?

31 December 2026 · [Original study](headline-importance-20261231.md) · [Blind labels](https://github.com/whr129/Hello-Stock/blob/ae969aa4698a72746e6797959a77638735875e9a/reports/eval/headline-importance-20261231.csv) · [Live results](https://github.com/whr129/Hello-Stock/blob/ae969aa4698a72746e6797959a77638735875e9a/reports/eval/headline-importance-live-20261231.csv) · [Replay](../../tests/evaluation/importance_comparison.py)

**Keep the multilingual screen and conservative copy grouping. Keep paid reviews and automatic downloads off in production.** The revised rules surfaced 13 additional useful headlines with the same number of false positives. Repeated coverage of a few incidents makes the gain in distinct business developments uncertain.

## Same 518 headlines, same live reviewer

We replayed the original 100-company sample from December 25–29, Eastern time. Two blind LLM reviewers had agreed that 229 headlines merited investigation. This includes 32 useful items found in an audit of skipped headlines. All percentages below use the same sample. They measure reading priority, without establishing truth or investment value.

| Selective review | Before | After | Change |
| --- | ---: | ---: | ---: |
| High-priority headlines passing directly | 90 | 90 | 0 |
| Headlines routed to Decisions | 254 | 274 | +20 |
| Unique requests needed | 248 | 268 | +20 |
| Proposed opens | 201 | 214 | +13 |
| Useful picks | 160 | 173 | +13 |
| Picks without reviewer consensus | 41 | 41 | 0 |
| Useful per proposed open | 79.6% | 80.8% | +1.2 pp |
| Useful found out of 229 | 69.9% | 75.5% | +5.7 pp¹ |
| Useful missed | 69 | 56 | −13 |
| Previously missed non-English headlines recovered | 0/22 | 10/22 | +10 |
| Estimated cost for each policy alone | $0.007952 | $0.008595 | +$0.000643 |

¹ Difference calculated before rounding. All 160 previous useful picks survived. Useful picks rose on each day, by 1, 2, 2, 1 and 7 respectively.

**Where the misses went.** Of the 32 useful skipped headlines, the new rules routed 19 for review, including 15 of 22 primarily outside English. Decisions retained 13 of those 19, including 10 outside English. Of the 56 total remaining misses, 13 never made the shortlist and 43 were rejected by Decisions. This makes model false negatives the larger measured bottleneck.

## Six original policies rerun

Each cell shows useful picks / proposed opens. Every model-assisted policy uses one shared live verdict for each identical headline and ticker list. The direct path passes specific, non-speculative actions or recognized-source figures with a business cue. New multilingual cues only qualify for review in the selective policy.

| Policy | Before | After | Unique calls after | Cost after |
| --- | ---: | ---: | ---: | ---: |
| High priority only | 65 / 90 | 65 / 90 | 0 | $0 |
| Business screen | 148 / 257 | 169 / 279 | 0 | $0 |
| Business screen, review ambiguous | 126 / 160 | 141 / 175 | 186 | $0.005968 |
| Expanded screen, open every candidate | 197 / 344 | 216 / 364 | 0 | $0 |
| **Expanded screen, review ambiguous** | **160 / 201** | **173 / 214** | **268** | **$0.008595** |
| Expanded screen, review every candidate | 139 / 159 | 152 / 172 | 358 | $0.011462 |

The earlier simulated reviewer returned **184/214** on the old rules. The live reviewer produced **160/201** on those same rules. The previous simulation overstated live usefulness. Comparing 184 to 173 directly would mix two changes.

- Reviewing every new candidate improved precision to 88.4% but lost 21 useful picks versus selective review.
- A broader test routed otherwise unselected headlines containing a non-ASCII letter, subject to noise and truncation guards. It needed 52 more requests for one additional useful pick, reaching 174/217. Accents and scripts are poor substitutes for business relevance.
- Raising the predicate threshold from 0.50 to 0.70 reduced the revised result to 160/195. Keep 0.50 for the next comparison. These scores have no demonstrated probability calibration.

## What changed across the whole archive

| Stage | Before | After |
| --- | ---: | ---: |
| Observed links over five days | 9,747 | 9,747 |
| Distinct normalized daily headlines with the same ticker hints | 8,037 | 8,037 |
| Reading leads after grouping | 8,037 | 7,016 |
| Entertainment cancellation exclusions | 532 | 61 |
| Ambiguous leads after exclusions | 254 | 406 |

The [grouping rule](../../src/news_agent/ingestion/dedupe.py) recognized 1,021 extra copies in three bursts, removing 471, 462 and 88 repeats respectively. It requires a long matching headline and a recognized publisher or station label. The capture path checks the company context, any body, revision and a 36-hour window against a direct anchor. Exact source receipts survive. We tightened the initial suffix matcher after it mistook times and production amounts for station labels. Unfamiliar credits remain separate.

All 20 grouped copies in the labeled sample had negative votes from both reviewers. This is limited evidence of safety. The 1,021 removed repeats were already outside the old paid shortlist. **Grouping improved diversity here. It saved zero measured Decisions calls under the old exclusion rule.** New language and incident cues added 152 review candidates across all five days.

A [separate blind audit](https://github.com/whr129/Hello-Stock/blob/ae969aa4698a72746e6797959a77638735875e9a/reports/eval/headline-importance-additional-20261231.csv) covered the 132 additional candidates outside the paired sample. Both reviewers flagged 125 as useful, 113 of them for one ticker. No extra Decisions calls were made for this check. The additional audit shares the same dates and news cycle. It cannot validate future event-level recall.

The 84 fictional severity controls improved from 21/28 to 26/28 immediate cases reaching the shortlist. Routine ignore cases reaching it also rose from 13/28 to 15/28. Keep urgent alerts independent. No notification or fetch ran.

## Cost and reproducibility

The live evaluation made **512 successful requests** for all 518 cases, including skipped leads for comparison. Six inputs repeated. All 512 reservations settled. GPT-6 Luna returned 164,181 input tokens, zero cache reads or writes and zero output tokens. At the [Decisions input rate](https://developers.openai.com/api/docs/guides/decisions) of $0.10 per million, estimated usage was **$0.0164181 total**. The two policy estimates overlap and must not be added. This is a usage estimate before account credits or pricing adjustments. Median client latency was 140 ms and p95 was 191 ms.

At this five-day volume and observed mean token count, 30 days of selective review would cost about **$0.049 before or $0.078 after**. That assumes one request per eligible row, no retries, and the same language mix. The estimate excludes article retrieval, extraction, ranking and alerts.

The [single predicate](../../src/news_agent/v2/importance.py) asked whether the article was worth opening for a specific business development directly involving a hinted company. It received the reviewed [GDELT Project](https://www.gdeltproject.org/) title, attribution and ticker hints. [GDELT metadata terms](https://gdeltproject.org/about.html) were checked for this run. No publisher article body, source link, database key, label or conversation was sent. The positive threshold was at least 0.50. The sample contains 344 original candidates, 160 ordinary skips and 14 entertainment exclusions. Rules were informed by the earlier miss audit, so this is a development set.

Run offline from the repository root. Neither command contacts a provider.

```bash
PYTHONPATH=src .venv/bin/python tests/evaluation/importance_comparison.py
PYTHONPATH=src .venv/bin/pytest -q tests/evaluation/test_importance*.py
```

The result CSV joins the original votes by anonymous ID. Repeated request IDs share the same probability, input count and client latency. The language flag only covers the original 22 audited misses. The supplemental flag marks newly eligible business cues. The additional audit uses separate anonymous IDs and flags the most frequent ticker. The original private archive replay reproduced the blind file byte for byte and all 518 updated routes. Its [freeze command](../../tests/evaluation/importance_probe.py) now also writes `routes.csv`.

**Next check** — Freeze these rules and score a fresh non-holiday week by distinct incident and company. Review missed reports across languages, investigate contradictory versions and measure how often an authorized article supplies new evidence. Do this before enabling automatic downloads.
