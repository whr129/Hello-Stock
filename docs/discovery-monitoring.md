# Theme regression and continuous evaluation

[Scorecard](discovery-evaluation.md) · [Ongoing review](discovery-evaluation.md#ongoing-product-evaluation) · [Run the checks](../tests/evaluation/discovery/README.md) · [Weekly skill](../skills/weekly-review/SKILL.md)

**Status.** The offline regression comparison, historical market calculation
and Telegram text preview are implemented. The production check found 10
private candidates, zero approved themes and zero published theme records.
The live theme hit rate is **unavailable**. Scheduled evaluation delivery
requires the new discovery data and opted-in weekly report path.

## What counts as catching a trend?

| Question | Measurement |
| --- | --- |
| Did we find a genuine mechanism? | Compare first approvals and misses with independently reviewed evidence. Start the detection clock when the third independent issuer qualifies. |
| Did the business change persist? | At approval, freeze a dated milestone and what would disprove it. At each horizon cite later permitted disclosures as confirmed, contradicted or unresolved. A quiet period is unresolved. |
| Did the market move in the expected direction? | Directional hit on an equal-weight basket of the originally supported companies. |
| Was it just an industry move? | Separate the sector's return relative to the market from the basket's return relative to its sector. |
| Did the new software improve? | Replay the previous and proposed versions on identical frozen cases. Expose individual losses even if a new gain masks them in aggregate. |

```mermaid
flowchart LR
    A[First approved theme] --> F[Freeze time, direction, companies and evidence]
    F --> B[Later issuer disclosures]
    F --> P[Adjusted prices after market close]
    B --> Q[Business confirmation]
    P --> M[30, 90 and 180 day outcomes]
    R[Version regression and weekly review] --> W[Private weekly summary]
    M --> Z[Closed month]
    Q --> Z
    Z -->|First weekly report after month end| W
    W -->|Opted in| T[Telegram with evidence follow-up]
```

## Historical price check

**Exploratory proxy only.** The [existing V2 archive](../reports/eval/v2-evaluation-20261224.md)
contains 192 selected releases across six issuers and 748 regular sessions
through December 23, 2026. It contains no approved discovery signals.
To exercise the price calculation, use all non-earnings releases with a
whole-word “AI” or “artificial intelligence” in the title, ignoring case.
Use the latest release per issuer in a rolling 30-day window. On the third
distinct issuer, freeze those names, assume an upward direction and clear
the window. Allow 15 minutes after publication, using 23:59 New York for
date-only releases. This is a retrospective keyword rule. It skips business
mechanism checks and Decisions approval. It cannot earn discovery credit.

| Trigger | Frozen members | First eligible open | 30-day basket | SOXX | QQQ | Basket less SOXX |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| Jan 22, 2025 | AMD, INTC, TER | Jan 22 | −2.71% | −4.62% | −0.66% | +1.91 pp |
| Oct 14, 2025 | AMD, INTC, MCHP | Oct 14 | +0.32% | +3.91% | +2.20% | −3.59 pp |
| Oct 12, 2026 | AMD, INTC, TER | Oct 13 | −23.32% | −12.16% | −6.64% | −11.16 pp |

| Horizon | Mature | Pending | Basket rose | SOXX beat QQQ | Basket beat SOXX | Basket beat QQQ | Median vs SOXX |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 30 days | 3 | 0 | 1/3 | 1/3 | 1/3 | 0/3 | −3.59 pp |
| 90 days | 2 | 1 | 1/2 | 1/2 | 1/2 | 1/2 | −3.33 pp |
| 180 days | 2 | 1 | 2/2 | 1/2 | 0/2 | 1/2 | −3.56 pp |

Both mature baskets rose over 180 days and both trailed semiconductors.
Counting only positive returns would overstate the value of the company links.
Three overlapping baskets with recurring issuers cannot establish a reliable
signal or support a statistical regression. Keep this rule as a diagnostic.
Never tune the approval or ranking policy to these outcomes.

### Market measurement

- Freeze a stable mechanism ID, first usable approval time, policy version,
  directional hypothesis, member identifiers and benchmark choices **before**
  reading future prices. Keep the immutable denominator through withdrawal,
  failure or delisting. A restored theme cannot earn a second discovery.
  Record a later first-brief time separately when measuring owner experience.
- Use the next regular open strictly after approval. End at the first regular
  close on or after the New York approval date plus 30, 90 or 180 calendar days.
  Never use a close that has not happened by the evaluation cutoff.
- Compute each member's adjusted close divided by its adjusted entry open
  minus one. Take the arithmetic mean once, with no rebalancing. Use the same
  dates for both references. Multiply each return difference by +1 for upward
  and −1 for downward hypotheses. Positive signed excess is a hit. A tie
  earns no hit. Return raw performance too. One percentage point is 0.01.
- A window that has not closed is pending. A missing entry, exit or delisting
  value makes the entire basket unavailable. A mixed thesis or empty basket
  stays unscored. Never drop a losing member, silently replace a ticker or
  substitute a current index member. Verify calendar completeness, corporate
  actions and ticker changes before loading the files.
- For semiconductors use [SOXX](https://www.ishares.com/us/products/239705/ishares-phlx-semiconductor-etf)
  for sector context. For prospective US coverage use a broad reference such as
  [VTI](https://investor.vanguard.com/investment-products/etfs/profile/vti).
  The archived study contains [QQQ](https://www.invesco.com/qqq-etf/en/about.html),
  a Nasdaq-100 comparison, and no VTI series. Disclose benchmark overlap and the
  single price vendor. Do not mix benchmark versions in one cohort.
- Use 90 days as the proposed main trend horizon. Thirty days is an early
  diagnostic and 180 days tests persistence. Report all three. Keep the V2
  one- and five-session event study separate. With more data, group overlapping
  mechanisms, repeat issuers and dates when estimating uncertainty.
  [Event-study methodology](https://www.bu.edu/econ/files/2011/01/MacKinlay-1996-Event-Studies-in-Economics-and-Finance.pdf)
  informs the timing. Other announcements and common exposures can drive returns.

## Recurring review and Telegram

| Trigger | Work | Owner sees |
| --- | --- | --- |
| Every change | Replay the same held-out cases against the accepted build. Flag lost valid proposals, approvals, increased false approvals, duplicate proposals or missed suspensions. | Release reviewer sees case IDs. A critical defect blocks promotion. |
| After each market close | Import permitted adjusted prices for the frozen members and benchmarks into evaluation storage. Recheck due horizons and data gaps. | No additional message. Discovery, MCP and urgent alerts have no market-price dependency. |
| Monday, 18:00 New York | Audit the previous Monday through Sunday. Compare with the previous complete week. Keep expected, failed, eligible, approved, missed, withdrawn and unrated counts. | One compact quality section in the opted-in weekly review. Show coverage gaps, detection lag, repeats and fallback when measured. |
| First weekly report after month end | Group outcomes by actual exit month. Resolve later commercial milestones independently. Reconcile late prices as labelled amendments. | Measured counts, direction hits, sector and market comparisons, unresolved business claims, gaps and the main miss. |
| On request | Resolve the original theme, evidence and subsequent change privately. | A follow-up explains which assumption changed and which price interval was used. |

**Delivery boundary.** Compute the numbers in the evaluation worker. The host
appends a validated aggregate to the weekly message after skill execution.
The skill cannot infer ratings, request prices, alter benchmarks or send.
Use the weekly receipt and a unique owner, schedule and period key. Store the
policy version separately so a change cannot trigger a resend. Include one
section per owner and closed month in the weekly message. Handle a missed
week by checking the last confirmed receipt. Never resend an ambiguous attempt.
Keep corrections visible even during a quiet market. Missing assessments
remain pending. Do not send an empty routine report just to display zeros.

The [preview](../src/news_agent/evaluation/discovery/market.py) already renders
weekly signal counts, optional adjudicated theme counts and monthly relative
results. The production scheduler, price import, disclosure review, period
comparison and receipt wiring belong to R5 shadow operation and R7 delivery.
Test delivery previews, owner authorization, duplicate prevention and recovery
before enabling sends. Never feed outcomes back into live ranking automatically.
