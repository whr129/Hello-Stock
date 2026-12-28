# Discovery cloud implementation record

**[PR #54](https://github.com/whr129/Hello-Stock/pull/54) · offline verification in progress · no promotion.** Based on `cbb552c064bc09320566c02d85677d1be633b805`.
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
- R1–3. Synthetic coverage, capture, checkpointed import, evidence and vote rehearsal.
- R4–5. Restricted views, seven on-demand reads, five skills, B ordering, recorded C.
- R6. P1 offline retrieval and peer comparisons only. Broader trials remain pending.
- R7. Private receipt, approval and correction previews without a transport.
- R8. Scoring-only rehearsal behind an explicit switch. No legacy retirements.
- [Engineering checklist](../../docs/discovery-engineering.md) and [product plan](../../docs/opportunity-discovery.md).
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

### Verification checkpoints

First review revision 344618a reproduced 994 passed, one skipped in 98.47 s.
[CI](https://github.com/whr129/Hello-Stock/actions/runs/52290870289/job/161713843496)
matched 994 and one in 63.39 s. Ruff and container passed as well. One synthetic
V2 report retained the same reference, passage and vector dimension after
0013 → 0016 → 0013 → 0016 and an independent restore. No live backup involved.

The reader review (f72e4ec) corrected future-poll leakage in historical counts,
an omitted supersession warning and cutoff handling. Four new failing controls
showed a rename could get past a prior approval or veto, reduced quote limits
went unnoticed at vote time, and an amendment could supply positive support.
6857cf4 now holds those cases. Different names for one product need a reviewed
split. The focused discovery suite passed 170 tests in 15.12 s after the fixes.

### Evidence retrieval · 5ad3a4f

Eight synthetic searches, 12 required citations, three challenges, 24 eligible
passages per search, 22 with available fixture vectors. Each arm has five slots.

| Method | Query hits | Citations | Challenges | Passages returned |
| --- | --- | --- | --- | --- |
| Text | 6/8 | 9/12 | 2/3 | 16 |
| Vector | 6/8 | 10/12 | 3/3 | 17 |
| Fusion | 8/8 | 12/12 | 3/3 | 22 |

Fusion returns more text. No real token savings or quality advantage established.
P1 retrieval is an offline experiment, separate from the read catalog.
