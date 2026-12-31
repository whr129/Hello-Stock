# Can we trust the events going into theme discovery?

31 December 2026 · Local comparison with `9c76245` · [Reader design](../../docs/v2-capture.md#selective-article-reading)

**Hold production activation.** The new pipeline recovered five correctly cited
events, including one about Microsoft. All five came from development data.
It missed all six qualifying events on the separate holdout. Today's live
sample did not establish an end-to-end yield for our 100 companies.

## What changed

| Step | Implementation | Remaining limit |
|---|---|---|
| D · Download | Match the main article's structured date and title, accept dated wire formats and exclude related items and quoted blocks. | A page with several possible articles still fails closed. |
| E · Extract | Keep direct company actions. On abstention, ask Decisions to check a bounded claim with named parties, stage and paragraph. Require a score of at least 0.85 and revalidate the claim locally. | The model cannot recover a claim the local rules never propose. |
| F · Store | Official releases and publisher articles use the same private event structure with separate source identity, revision, timestamps and citations. Official releases reuse captured excerpts locally. | A publisher cannot supply an issuer vote. Model access to articles needs its own grant. |
| G · Deduplicate | Combine identical detailed passages or equivalent earnings values for one company, metric, currency and period. Recheck current sources when reading. | Rewritten deals can remain separate. Conflicting earnings amounts stay visible as separate claims. |

## Today's news

Two [GDELT](https://www.gdeltproject.org/) feed windows used the existing
100-company registry and unchanged headline scoring. Each distinct request
ran once. One sample per selected host went through the same robots-aware,
no-retention probe. Both readers saw identical bytes in the paired check.

| UTC feed window | Headlines | Registry matches | Scored | Selected at 0.50 | Estimated cost |
|---|---:|---:|---:|---:|---:|
| 15:47 | 4,295 | 30 | 29 | 10 | $0.0010464 |
| 16:02 | 4,424 | 29 | 29 | 7 | $0.0010504 |
| **Total** | **8,719** | **59** | **58** | **17** | **$0.0020968** |

| Same-day checks | Before | After |
|---|---:|---:|
| Publisher hosts passing strict page checks | 4/13 | 4/13 |
| Events extracted from 40 official feed items, ignoring age | 0 | 2 |
| Events from the two items inside the 72-hour window | 0 | 0 |

An initial text and calendar-date screen suggested 7/13 readable hosts.
The stricter paired check rejected four ambiguous bodies, two missing dates,
one restricted page, one thin page and one unconfirmed robots policy.
Access checks alone do not grant storage or model rights. No publisher bodies
from these windows were sent to the model. The 17 picks measure volume only.

All 20 registered official feeds responded. Their two latest items per feed
had a median excerpt length of 305 characters. The two extracted dividend
declarations from Marvell and Teradyne were about 499 and 1,243 hours old.
Only Tesla and CSX had items inside 72 hours. Neither provided a supported
event under these rules. The previous extractor was applied to the same text
offline because it had no official-feed worker.

## Article extraction on newly sampled releases

The separate licensed sample covered 48 previously unused UK government news
pages dated July 14 through December 18. We replayed the listed timestamp plus
four hours as observation time. Both readers accepted 44/48. Four articles
fell outside the publication window. No live publisher article was substituted
with government data in the application.

Independent reviewers labeled the releases without the predictions. A hit
requires the right action, **all and only** the affected companies and an
accepted supporting passage. We compared passage text where removing block
quotes changed paragraph numbers. A release can count at most once for
coverage. The 28 readable negative cases produced no events in either version.

| Measure | Before | After |
|---|---:|---:|
| Development positives covered | 0/10 | 5/10 |
| Separate holdout positives covered | 0/6 | 0/6 |
| Total positive releases covered | 0/16 | 5/16 (31.3%) |
| Correct events / emitted | 0/1 | 5/5 |
| Positives naming a registry company covered | 0/2 | 1/2 |
| Previous 64-release benchmark, local rules only | 14/15 | 14/15 |

The sample tests extraction before the production publisher and headline
company filters. Five correct outputs are too few to estimate precision
reliably. Only the Microsoft event matched the registry. The other four
cannot enter the current stock workflow on the strength of this test.

| Correctly identified development | Method | Paragraph |
|---|---|---:|
| [Fine involving three fragrance suppliers](https://www.gov.uk/government/news/major-fragrance-suppliers-fined-85-million-by-the-cma-for-illegal-collusion) | Local, recovered missing parties | 5 |
| [Proposed coatings merger remedies](https://www.gov.uk/government/news/cma-considers-remedies-to-resolve-coatings-merger-concerns) | Decisions | 2 |
| [Investigation involving three travel and leisure companies](https://www.gov.uk/government/news/travel-and-leisure-businesses-investigated-over-pricing-practices) | Decisions | 2 |
| [Proposed Microsoft designation](https://www.gov.uk/government/news/cma-takes-first-steps-to-ensure-choice-in-business-software) | Decisions | 1 |
| [Wayfair fine](https://www.gov.uk/government/news/cma-fines-firms-6-million-for-misleading-sales-tactics) | Local | 12 |

### What the experiments cost

All 109 live [Decisions](https://developers.openai.com/api/docs/guides/decisions/)
requests used `gpt-6-luna` and settled in an isolated evaluation ledger.
The [usage calculation](../../src/news_agent/v2/importance.py) estimated
cost from returned tokens at $0.10 per million uncached inputs. These are
pre-credit estimates. They exclude infrastructure and taxes.

| Experiment | Live calls | Cost | Exact hits |
|---|---:|---:|---:|
| Headline scoring, shared by both versions | 58 | $0.0020968 | Unlabeled |
| Previous extractor, same 44 readable releases | 0 | $0 | 0 |
| Initial model experiment, development only | 18 | $0.0021396 | 2 |
| Separate action, participant and evidence questions, both sets | 30 | $0.0042705 | 3 |
| Final claim checks, both sets | 3 | $0.0001278 | 5 |
| **Entire experiment including iterations** | **109** | **$0.0086347** | |

Replaying the separate questions with a local eligibility check would have
used 3 of the 30 original answers for $0.0004492, preserving all three hits.
The final three live calls checked exact claims instead. Two of the five
hits came from local rules. The holdout had no eligible claims for the final
model to score. Its six misses include indirect funding announcements,
regulatory proceedings and a joint agreement. Lowering the confidence cutoff
would recover none of them.

At the measured request sizes, 1,000 headline scores cost about $0.036 and
1,000 final claim checks about $0.043. The latter estimate uses just three
calls. A monthly forecast needs observed volumes of permitted pages and
eligible claims. The two samples cannot establish that conversion rate.

## Release decision

Keep reading and model checks off pending a fresh, permitted company-news
sample. Prioritize finding the main article on multi-story pages and proposing
indirectly worded events with explicit parties. Freeze a new holdout before
tuning. Measure exact current events per 100 selected headlines, missed
events, wrong-company claims, false merges and cost per correct event.

The isolated PostgreSQL suite passed 1,947 tests. One external source-pack
test was opt-in and skipped. Ruff and Alembic schema checks passed. Fictional
cross-source tests exercised equivalent revenue amounts, a corrected amount,
conflict handling, source removal and grant changes. No real-world event
deduplication accuracy estimate is available from this sample.

Source terms for the licensed sample are in the [GOV.UK terms](https://www.gov.uk/help/terms-conditions).
Contains public sector information licensed under the
[Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).
