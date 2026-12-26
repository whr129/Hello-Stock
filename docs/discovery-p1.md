# P1 · Improve the research and decide when to interrupt

[Product plan](opportunity-discovery.md) · [P0](discovery-p0.md) · [Codex tasks](discovery-mcp.md) · [Evaluation](discovery-pilot.md#p1-comparisons)

P1 builds on dated P0 briefs. The investor should be able to challenge an
idea, compare it with peers and revisit only what changed. Test each improvement
independently. If a data source, model or feature is unavailable, keep the
verified P0 experience and label the missing comparison.

## 1. Evidence retrieval

**Investor question** — Can you find the relevant part of an old release without
making me read every document again?

Begin with an issuer, theme, product or financial question. Allow a date range,
source type and event family. Preserve exact terms for company names, tickers,
units, amounts and product identifiers. Use related language to find passages
such as “qualification moved into serial manufacturing” for “production ramp.”

The [existing hybrid search](v2-capture.md#discovery-and-search) combines
keyword and optional vector matches. P1 adds investor-facing passage selection
and context checks.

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
for each. Start with factual comparisons. Test optional OpenAI Decisions
assessments on ambiguous cases only after establishing that baseline.

| Dimension | Evidence required | Example explanation |
| --- | --- | --- |
| Novelty | Previous compatible review and underlying event | First production order after trials |
| Momentum | Comparable periods and distinct business milestones | Two manufacturers progressed to shipments |
| Materiality | Disclosed scale relative to a relevant business measure | Order value known, segment share unknown |
| Confirmation | Independent events, issuers and origins | Three articles repeat one announcement |
| Exposure | Product link and beneficiary disclosure | Testing use disclosed, customer inferred |
| Attention gap | Dated peer measures from section 2 | Lower analyst coverage, mixed media attention |
| Contradiction | Evidence against the current claim and its timing | Customer postponed deployment |

For each dimension show the observation, uncertainty and effect on priority.
A material contradiction can move a previous idea to reassessment even when
other evidence is strong. Do not average away a withdrawal. Keep unassessed
dimensions unknown. Compare close alternatives in words and show what additional
fact would change the ordering.

The [current materiality assessment](v2-scoring.md#budget-and-scoring) remains
distinct from this proposal, the legacy attention score, alert urgency and
future stock returns. Evaluate the optional model on the same eligible evidence
as the simpler method. Preserve versions, costs and reasons for abstention.
Keep research and alert spending separate. Reuse unchanged assessments where
permitted. Stop additional spending at the budget limit. An ambiguous request
must be reconciled before another charge.

**Accept when** a reviewer can explain a selection and the strongest excluded
alternative without reading a single composite score. A timeout, missing score
or exhausted budget preserves the evidence and labels the fallback. No model
can publish an unreviewed theme, authorize spending or send a message.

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
MCP. A client may supply a permitted public snapshot reference for comparison.
If coverage, roster or scoring versions differ, compare only compatible facts.
Show unavailable comparisons and let the investor establish a new baseline.

**Accept when** two reviews of the same period agree, an intervening correction
appears once as a change, and a new quarter updates the relevant milestone
without rewriting the old rationale. Missing history cannot produce “unchanged.”
A dismissed idea can return only after genuinely new evidence.

## 5. Delivery and feedback

**Investor question** — Can I trust an interruption to be worth my time?

Start with private previews and zero sends. After separate release approval,
offer the single owner an opt-in daily research summary and weekly review.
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
- **Ceiling** — Propose zero to three proactive research notifications per
  owner-local day, including scheduled summaries and correction messages.
  Count each sent message. Use the remaining allowance for corrections before
  new ideas. At the cap, queue unresolved changes for the next permitted review.
  On-demand replies and operational notices are separate.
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
weekly output, four corrections near the cap, a duplicated story, an ambiguous
send, a revoked source and a reply from the wrong chat. Show what was withheld
and why. Only the authorized owner can rate the correct confirmed item once.
Disabling delivery stops new sends without losing the evidence history.
