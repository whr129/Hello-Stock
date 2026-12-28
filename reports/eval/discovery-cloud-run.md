# Discovery cloud implementation record

**In progress · no promotion.** Based on `cbb552c064bc09320566c02d85677d1be633b805`.
Python 3.12.14, isolated PostgreSQL 16 and pgvector, virtual dates, fictional companies,
reviewed local fixtures, no private data or paid API access. No VPS, Telegram or
production operations. PR #53 reference 888 passed, one skip. Own frozen V2
reply replay passed 13/13 with zero calls or sends. Disposable baseline 888 passed, one skipped in 86.76 s.

## Work log

- R0. The legacy scheduler writes projections after scoring. The daily renderer,
  CLI, V2 MCP, Telegram aliases and health read current snapshots. Exact message
  replies use runtime references and pinned revisions. Replay, exports, regression
  and retention require those histories. Urgent alerts use a separate outbox.
  Keep all these paths until a later authenticated cutover.
- R1–R8 pending. Run the [engineering checklist](../../docs/discovery-engineering.md).
- A–E pending. Mandatory unresolved checks include independent archives, rights,
  real decisions, owner ratings, elapsed sessions, market exits, opt-in and recovery.

### R0 gap report · frozen pack 202b962

Fictional optics-v1 covers 12 companies across Nasdaq and NYSE. SIMA (manufacturer),
SIMB (supplier with two share symbols) and SIMC (seller) have simulated primary
permission. SIMD–SIML have no primary permission. A failed C interval leaves
only two checked issuers. No actual feed was admitted. The roster simulation
separately preserves 9+91 and 10+90 status counts and the sealed six-name ranking.
For a real trial review a buyer, upstream test supplier, infrastructure provider,
module manufacturer and alternate seller in that order. Zero verified new endpoints
or licensing records are available in the pack. Require issuer identity,
original URL, archive inventory, correction times, rights per use and measured
incremental yield before recommending any. Provider cost is $0 offline.
Live spend is blocked pending a reconciled ledger, rate card and review.

## Intermediate results

```mermaid
flowchart LR
  O[Reviewed synthetic roster] --> A[Admitted articles and passages]
  A --> E[Versioned events]
  E --> D[Hybrid match comparison]
  E --> G[Three independent issuers plus recorded vote]
  G --> T[Approved or locked theme]
  T --> V[Restricted evidence views]
  V --> R[Seven pinned discovery reads]
  R --> S[Five skills and B or simulated C]
  S --> P[Private preview receipts]
  T --> H[Frozen outcome cohort]
  H --> W[Weekly and closed month previews]
  W --> P
```

R1–3. Commits 2dd7060, b5cb89d, d96ac43 and e27b1a3 add dated eligibility,
isolated storage, hybrid comparisons, ledger guards, capture and recorded votes.
bc9f621 and 1a34e81 add private preview records and restricted views.
aa3ac82 extends the independent existing market evaluator and peer comparisons.
The first 20 PostgreSQL walkthrough, preview and matching checks passed.

| Virtual date in 2026 | Original or control | Additional independent branch |
| --- | --- | --- |
| May 6 | A ships, hold | Same |
| May 9 | B orders $12m after $3m trials, hold | Same. Orders are not revenue. |
| May 10 | Shared order or refusal, no approval | C commissions testing. Three issuers and a high recorded vote approve one theme. |
| May 12 | No prior approval to announce | B withdraws the figure. Lock, cancel positive, preserve A and earlier citations. |

No live approval, alert or notification occurred. The separate packet benchmark
uses 14 labelled synthetic pairs with 12 distractors each. Four direct matches
are excluded from candidate recall. Counts include one missing vector for C and D.

| Arm | TP / FP / FN | Non-direct recall at 10 |
| --- | --- | --- |
| A · direct + V2 | 4 / 0 / 3 | 0/3 |
| B · text | 6 / 0 / 1 | 2/3 |
| C · cosine | 6 / 0 / 1 | 2/3 |
| D · fusion | 7 / 0 / 0 | 3/3 |

D passes the tiny wiring challenge only. Real holdout, alert latency and source
rights remain required. The separate adversarial scorer intentionally observes
four false approvals, one missed suspension and a missed agent correction.
It must keep blocking release on those controls.
