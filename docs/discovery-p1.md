# P1 · Improve the research and decide when to interrupt

[Product plan](opportunity-discovery.md) · [P0](discovery-p0.md) · [Codex tasks](discovery-mcp.md) · [Evaluation](discovery-pilot.md#p1-comparisons)

P1 builds on dated P0 briefs. The investor should be able to challenge an
idea, compare it with peers and revisit only what changed. Test each improvement
independently. If a data source, model or feature is unavailable, keep the
verified P0 experience and label the missing comparison.

**Next product decision** — Does a better evidence packet shorten a repeat
investigation without hiding something that could change the conclusion?
The [offline comparison](../reports/eval/discovery-cloud-run.md#matching-and-retrieval)
found more citations with fusion and returned more passages. The
[byte-limited check](#offline-packet-comparison) below tests what fits for
three follow-ups. Next measure time to a correct answer, tokens and uncited
claims with independent reviewers and a fixed model input budget. Test peer
context and explanations separately so an improvement can be attributed to
one change. Keep notifications in preview until the owner reviews misses.

## 1. Evidence retrieval

**Investor question** — Can you find the relevant part of an old release without
making me read every document again?

Begin with an issuer, theme, product or financial question. Allow a date range,
source type and event family. Preserve exact terms for company names, tickers,
units, amounts and product identifiers. Use related language to find passages
such as “qualification moved into serial manufacturing” for “production ramp.”

[P0 deduplication](discovery-data-design.md#deduplication) requires hybrid
search to identify possible copies. P1 evaluates [hybrid search](v2-capture.md#discovery-and-search)
for investor-facing passage selection and context checks. Freeze event grouping
for this comparison so a ranking change cannot alter the underlying evidence.

1. Search only authorized evidence known at the requested time. Rank relevant
   passages by directness, period match and independent support. Collapse copies.
2. Return the shortest useful passage with its source and date. Preserve
   speaker, units, fiscal period, qualifications and surrounding negation.
   Expand to a neighboring passage if a denominator or comparison is missing.
3. Search for conflicting evidence and later revisions separately. Identify
   the strongest challenge. “No contradiction found in the available evidence”
   is different from confirmation.
4. Keep an exact citation path for an existing claim. A fresh topic search can
   surface other documents but cannot silently replace a cited revision.

**Accept when** a paraphrase finds the right supplier without inventing a
relationship. A passage near the end of a long document beats opening boilerplate.
If $350m of orders is cited without the $710m total, retrieve both before giving
a share. If the total is unavailable, omit the percentage. Missing vectors still
allow exact search. Test the same query after a correction and access revocation.

### Offline packet comparison

The [synthetic benchmark](../tests/unit/test_discovery_retrieval.py) holds
event groups fixed. Each query allows five whole quotations and the same
UTF-8 byte limit per method. Sizes include compact JSON, citations, dates
and gap flags. The question and internal search diagnostics are excluded.

| Limit | Method | Withdrawal bytes | Missing total bytes | Supplier bytes | Required citations |
| --- | --- | ---: | ---: | ---: | ---: |
| 768 | Text | 354 | 658 | 650 | 3/4 |
| 768 | Vector | 354 | 658 | 404 | 4/4 |
| 768 | Fusion | 354 | 658 | 687 | 4/4 |
| 512 | Text | 354 | 385 | 366 | 2/4 |
| 512 | Vector | 354 | 385 | 404 | 3/4 |
| 512 | Fusion | 354 | 385 | 403 | 3/4 |

All methods found the withdrawal using a reviewed link from the original
order to its replacement. Only the withdrawal appeared in current results.
An authorized order from before the search window can establish the event
family. Only passages inside the window contribute matches or quotations.

All methods retained the $350m order and flagged the unavailable total,
so no percentage is supported. At 512 bytes
every method dropped the buyer’s denial and set `opposition_incomplete`.
Hold the conclusion until the challenge can be reviewed. Text alone returned
boilerplate for “production ramp” and missed the unfamiliar supplier.

Reproduce with `PYTHONPATH=src .venv/bin/pytest -qs tests/unit/test_discovery_retrieval.py`.
These hand-authored vectors and passages test retrieval only. Token use,
answer quality, review time and cost remain unmeasured. MCP stays unchanged.

## 2. Attention gaps

**Investor question** — Is the company benefiting from the trend receiving
unusually little attention compared with similar businesses?

Start with a company that already passes the P0 exposure test. Compare the same
dated measure across US operating companies in the same business and roughly
half to twice its market capitalization. Exclude the target, count each peer
once, and show the date, selection rule, peer count, median and missing values.
Use at least five measured peers for a directional comparison in the pilot.
A broader sector comparison can be shown separately with its limitations.

| Evidence | What to show | What it cannot prove |
| --- | --- | --- |
| Analyst coverage | Number of contributors to the same forecast and period versus peers | Whether estimates are accurate |
| News attention | Independent relevant reports per issuer over the same 30 days, with comparable sources | Whether investors already know the story |
| Earnings revisions | Direction, period and contributor count as of the review | Whether growth will materialize |
| Price and valuation | Dated relative performance and comparable multiples when available and licensed | Mispricing or achievable returns |

Use **potentially overlooked** only when the business evidence is improving
and both analyst coverage and independent reporting are below their respective
peer medians. With one measure, state just that observation. Flag conflicting
signals such as substantial upward revisions or a large price move. With thin,
stale or incomparable data, return **unknown** and name what is missing.
The comparison cannot create a stock candidate by itself. Codex Finance can
investigate whether expectations already reflect the improvement.

**Accept when** a fictional supplier with four analysts versus a median of nine
and ten independent reports versus a median of six is described as having
lower analyst coverage and higher media attention. It gets no overall label.
Repeat with three peers, missing prices, a stock split and an old forecast.
A missing observation never becomes zero.

## 3. Decision support

**Investor question** — Why did this company outrank another, and how much of
that judgment rests on assumptions?

Show seven separate judgments. A reader should be able to inspect the evidence
for each. Test the added explanations while holding the [report policy](discovery-interfaces.md#ranking-and-report-generation),
eligible evidence and selection fixed.

| Dimension | Evidence required | Example explanation |
| --- | --- | --- |
| Novelty | Compatible earlier cutoff and underlying event | First production order after trials |
| Momentum | Comparable periods and distinct business milestones | Two manufacturers progressed to shipments |
| Materiality | Disclosed scale relative to a relevant business measure | Order value known, segment share unknown |
| Confirmation | Independent events, issuers and origins | Three articles repeat one announcement |
| Exposure | Product link and beneficiary disclosure | Testing use disclosed, customer inferred |
| Attention gap | Dated peer measures from section 2 | Lower analyst coverage, mixed media attention |
| Contradiction | Evidence against the current claim and its timing | Customer postponed deployment |

The required P0 theme vote remains separate from report selection.
For each dimension show the observation, uncertainty and effect on priority.
A material contradiction can move a previous idea to reassessment even when
other evidence is strong. Do not average away a withdrawal. Keep unassessed
dimensions unknown. Compare close alternatives in words and show what additional
fact would change the ordering.

The [current materiality assessment](v2-scoring.md#budget-and-scoring) remains
distinct from this proposal, the legacy attention score, alert urgency and
future stock returns. Record which evidence supports each explanation.
Preserve versions, costs and reasons for abstention.
Keep research and alert spending separate. Reuse unchanged assessments where
permitted. Stop additional spending at the budget limit. An ambiguous request
must be reconciled before another charge.

**Accept when** a reviewer can explain a selection and the strongest excluded
alternative without reading a single composite score. A timeout, missing score
or exhausted budget preserves the evidence and labels the fallback. A report decision
cannot publish a theme. The P0 Decisions vote is necessary but cannot authorize
spending, override evidence checks or send a message.

## 4. Research follow-ups

**Investor question** — I researched this three months ago. What do I need to
reconsider today?

| Request | Required response |
| --- | --- |
| “Since I last investigated” | Compare with the owner's explicit saved review point. Show its date. If absent, offer the latest dated brief or an explicit date, clearly labeled. |
| “Since the last report” | Use the last confirmed compatible report. A failed or uncertain send cannot advance that baseline. |
| “What argues against this?” | Show the original assumption, strongest contrary passage, effective date, affected claim and unresolved question. Include revisions and withdrawals. |
| “What changed this week?” | Group new, strengthening, weakening and closed cases. Carry forward unresolved milestones once. Skip unchanged narratives. |
| “What should I look at this weekend?” | Compare up to five supported themes with evidence of change, an indirect beneficiary when available, counterevidence and the next research question. |

Opening a message, asking a question or rating an item does not mark it reviewed.
Only the owner can set a private review point. Keep the private record outside
MCP. A client may supply an earlier cutoff or permitted evidence pin for comparison.
If coverage, roster or scoring versions differ, compare only compatible facts.
Show unavailable comparisons and let the investor establish a new baseline.

**Accept when** two reads at the same pin agree on the evidence, an intervening correction
appears once as a change, and a new quarter updates the relevant milestone
without rewriting the old rationale. Missing history cannot produce “unchanged.”
A dismissed idea can return only after genuinely new evidence.

## 5. Delivery and feedback

**Investor question** — Can I trust an interruption to be worth my time?

Start with private previews and zero sends. After separate release approval,
offer the single owner separate opt-ins for new theme approvals, a daily
research summary and a weekly review.
Keep the weekly review available on request. Prefer one compact message with
the change, affected company, risk and next question. The owner can request
sources or the dated comparison, then continue in Codex.

### Notification policy

- **Daily** — Zero to two new research ideas across all sectors. Group them
  into one summary. No routine push if nothing qualifies. If sources fail,
  show the gap on request and in operator diagnostics.
- **Weekly** — Group related developments. When scheduled on the same day,
  combine with or replace the daily summary. Repeated items earn no new credit.
- **Corrections** — Put material withdrawals first, linked to the original
  idea. They consume no new-idea slot. Bundle them where possible. A correction
  remains visible on the next read even when messaging is disabled.
- **New themes** — Send one message for each distinct high-confidence theme
  when first approved, even if 20 qualify in one day. No daily research cap.
  Include the mechanism, qualifying evidence, uncertainty, **Revert** and
  **Pause all**. Keep low-confidence leads silent. Prioritize material
  corrections, respect quiet hours and revalidate pending notices before sending.
  A rewording, reprint or additional supporting event earns no second approval ping.
  A supporting withdrawal or Revert requires an explicit owner **Restore**.
  Resuming automation cannot clear an individual lock.
- **Urgency** — Existing [immediate market alerts](market-research/alerts.md#what-reaches-telegram)
  retain their own rules, budget and limits. Research priority cannot override
  them. Avoid repeating an already delivered fact as a new research idea.
  Track all channels together when evaluating interruption burden.

Follow the [private Telegram rules](v2-telegram.md). Keep delivery off by default.
Verify owner, opt-in, quiet hours, freshness and current access. A short daily
summary keeps citations in the reply. Resolve “source?” against the original
message and revision. Never substitute newer evidence. Hold uncertain sends
for reconciliation. Pausing research delivery must preserve on-demand reads.

### How feedback changes the product

Use **Useful**, **Already knew** and **Irrelevant** for a specific idea. Allow
a separate report of a factual error. Existing [alert feedback](v2-feedback.md)
applies only to confirmed alert deliveries. Research feedback is a new private
workflow. Identify the intended idea in a multi-item brief. Do not infer a
negative rating from silence. Review aggregate misses, repeats and attention
burden before proposing a policy change. No automatic tuning or public ratings.

**Accept when** a week of previews includes a quiet day, combined daily and
weekly output, four corrections during a burst, a duplicated story, an ambiguous
send, a revoked source and a reply from the wrong chat. Show what was withheld
and why. Only the authorized owner can rate the correct confirmed item once.
Twenty distinct eligible approvals produce twenty distinct notice intents.
Twenty reprints produce none. Test pausing mid-burst and reverting one theme.
Disabling delivery stops new sends without losing the evidence history.
