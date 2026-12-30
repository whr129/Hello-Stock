# P0 · Find the development and remember the case

[Product plan](opportunity-discovery.md) · [P1](discovery-p1.md) · [Codex tasks](discovery-mcp.md) · [Evaluation](discovery-evaluation.md)

**Done means** the investor can start with no ticker, inspect an emerging theme,
follow the evidence to a company and return months later to learn what changed.
Each section describes proposed behavior and a test the engineering team can
demonstrate. An optical example alone does not complete P0.

**Next product decision** — Can the investor trust a discovery enough to
spend an hour investigating it? The [offline walkthrough](../reports/eval/discovery-cloud-run.md#walkthrough-and-source-gap-report)
shows the supplier’s order, a held two-company case and a later withdrawal.
The next review needs an independent inventory of releases, including missed
ones, and a beneficiary outside the obvious issuers. Measure the delay from
the third qualifying disclosure to the first supported brief. Record which
ideas the investor already knew before seeing them.

## 1. Coverage and source quality

**Investor question** — Which parts of the US market did you actually check?

Show the dated universe, reporting period, active sources, last successful
observation and missing intervals. Count issuers monitored for headlines,
issuers with verified primary coverage, issuers assessed and companies surfaced
separately. Give the denominator for each count and the reason for exclusions.
A successful poll that returned an old release cannot prove timely capture.

Maintain [one roster with two coverage statuses](opportunity-discovery.md#two-production-groups)
spanning Nasdaq and NYSE. Include demand
owners, manufacturers and upstream suppliers. Use the same identity, domicile
and share-class standards as the [roster review](v2-data.md#evidence-review).
NYSE support requires a change to the current Nasdaq-only eligibility rules.
Version that decision. Keep evaluation samples separate from collection membership.
Only primary-source review can move a company from discovery only to verified.
The change takes effect prospectively. A temporary feed outage leaves a
coverage gap without changing membership.

| Source | What it can establish | Product requirement |
| --- | --- | --- |
| Issuer releases, earnings materials and approved filings | What the company disclosed, including revisions | Verify issuer, original document, publication precision, rights to retain and quote, and usable passages. |
| Permitted call transcripts | Management's wording, expectations and qualifications | Identify speaker, period and original source. Keep expectations separate from reported results. Flag excerpts and missing sections. |
| Permitted independent reporting and macro sources | Attributed developments, context, corroboration and challenges | A selected full article can support a reported event. Cite the publisher. It cannot supply an issuer vote, a supplier contract or an urgent alert through this path. |
| Headline matches and companies outside coverage | Leads for source review | Keep private. Count coverage gaps and suggest new primary sources. Do not rank these leads or use them to trigger alerts. |

Prioritize sources that fill gaps in a supply chain. Check the right to store,
search and display text separately. Where rights or access are missing, keep
only permitted metadata and state the limitation. The [current scoring policy](v2-scoring.md#eligibility)
does not provide general SEC or transcript coverage. Validate amendments,
missing documents and capture delays against independent issuer archives.

**Accept when** a reviewer can reconcile a dated issuer list to its coverage,
tell an outage from a quiet period, and see why an out-of-universe company
was excluded. Demonstrate an alias change, two share classes, an NYSE supplier,
a late document and a disabled feed. Later enrollment cannot grant earlier credit.

## 2. Business events

**Investor question** — What changed economically, and how do we know?

Keep facts as fields on a versioned event. Record issuer, role, product,
milestone, period and direction. Preserve quantities, currency, units,
comparable prior value and denominator when stated. Cite the exact source
passage and revision for each field. Event validity is `active` or
`withdrawn`. A real cancellation stays active. A correction replaces only
the affected fields. Derive evidence strength and age from the sources.
Distinguish the date of the business event, publication, first observation,
correction and first use in research. Preserve date uncertainty.

| Event family | Distinctions the reader needs |
| --- | --- |
| Demand | Trial, qualification, purchase order, binding award, option, renewal or cancellation |
| Capacity and spending | Announced budget, committed spend, construction, commissioning or delay |
| Fulfilment | Backlog, shipments, recognized revenue, margin and cash conversion |
| Outlook | Prior and revised guidance, forecast period, management expectation or withdrawal |

**P0 requires [hybrid deduplication](discovery-data-design.md#deduplication)
(Dedup D).** After exact checks, use PostgreSQL full-text and vector search to
find likely copies and updates. Compare IDs, parties, product, dates, quantities
and commercial terms before grouping. Count syndication once and preserve
citations. Buyer and seller accounts of one order still describe one order.
Keep ambiguous cases separate without extra confirmation credit. No Decisions
call resolves duplicates. A correction replaces the affected field, while a
date edit carries no new substance.

**Accept when** ten copies of one award count once, a different award on the
same day survives, and a correction changes the current view without changing
what was known earlier. A $12m order cannot become $12m of revenue. Trial and
production orders in the [example](opportunity-discovery.md#example-research-brief)
cannot support a like-for-like growth percentage. A missing denominator blocks
a share calculation. Pass the [P0 deduplication benchmark](discovery-verification.md#p0-deduplication-benchmark)
and verify the exact and text fallback when vectors are unavailable.

## 3. Theme discovery

**Investor question** — What is gaining commercial traction before I know what to search for?

Twice daily, group related events across companies. A generative model
proposes a specific business change with cited event references, or no theme.
Check new proposals against known aliases, including suspended themes.
An industry label, a recurring phrase or a model suggestion alone is insufficient.
Show the proposed name, mechanism, dated supporting and opposing events, distinct
issuers, sources, first observation and data gaps to the reviewer.

| Horizon | Reader takeaway |
| --- | --- |
| Latest 7 days versus prior 7 | Show changes in distinct qualifying events and issuers, with the same underlying coverage. |
| Last 30 days | Identify independent confirmation and commercial progression, including delays, cuts and reversals. |
| Up to 90 days | Distinguish a sustained development from a single announcement, reporting season or newly added feed. Show gaps. |

Only describe momentum as rising when comparable evidence shows broader
participation or a stronger commercial commitment. State which changed.
An increase in article volume alone cannot qualify. Keep a mixed verdict when
orders rise but deliveries slip. Follow the [existing growth rules](v2-capture.md#operator-review)
for numeric growth. A zero prior count permits an absolute first occurrence.
Missing or incompatible periods make the comparison unavailable.

### How a theme progresses

| Stored state | Condition | Investor experience |
| --- | --- | --- |
| Candidate | A private proposal, including holds and rejected votes | No publication or ping. Retain the reason and which evidence would change the decision. |
| Approved | Three independent events from three issuers’ own disclosures within 30 days, plus high-confidence Decisions approval | Available in private research. One first-approval ping after opt-in. |
| Suspended | Supporting evidence withdrawn or owner Revert | Block current use, cancel pending positive notices and require explicit restoration. |

Calculate support and momentum as of the review. A proposal with only one or
two issuers stays private. Show weakening evidence against the affected
assumption. The shortlist requires fresh change and a supported beneficiary.

Use a one-to-one match between distinct issuers and independent events.
Three companies discussing one project do not qualify. Require a common
economic mechanism and no unresolved material contradiction. Run [the
approval checks](discovery-data-design.md#6-discover-and-approve-themes) and
[calibrated vote thresholds](discovery-data-design.md#spending-and-calibration) before
publication. If the model is unavailable or the budget exhausted, hold privately.

Owner intervention is optional. The owner can revise, merge, reject or defer
proposals, revert a published theme or pause automation. A manual edit cannot
bypass the evidence and model gates. Preserve the evidence, policy version,
decision time and any override. Never republish unchanged rejected evidence.
**A supporting withdrawal or an owner Revert locks the affected theme.**
Suspend current use immediately. Require fresh qualifying evidence, a valid
Decisions vote and explicit owner restoration before it can return. Neither
a renamed theme nor a general resume may clear the lock.
Unapproved candidates stay private. Distinguish a
stale theme from a disproven one. A lapse in coverage is never a bearish signal.
Theme support by two issuers does not qualify an industry for the separate
[scored breadth calculation](v2-scoring.md#budget-and-scoring).

**Accept when** a blind example finds a new subtheme without a supplied ticker
or phrase, suppresses a wave of reprints and shows a negative revision. Adding
an issuer cannot create artificial momentum. No hidden proposal appears in a
reader response. Two issuers never trigger an approval call. Three eligible
issuers with a low-confidence vote produce no publication or ping.

## 4. Beneficiaries

**Investor question** — Who could get the next order and why might I miss them?

Read industry from the dated company record. Link each theme to its events
and independently supported companies. Record role and positive, negative or
mixed direction. Follow spending from the buyer to a product, supplier,
enabling infrastructure or scarce capability. For each step show the evidence, date and whether the
connection is disclosed or inferred. Require a dated disclosure from the named
beneficiary about its own exposure. Mark contract status and materiality unknown
where the issuer gives no scale. Similarity can suggest a lead, never a customer.

| Role | Example reason to investigate | What could break the link |
| --- | --- | --- |
| Direct seller | Sells the product whose orders increased | Demand displaced another product line |
| Supplier | Provides testing equipment used in production | Manufacturer reuses installed equipment |
| Infrastructure provider | Supplies substations needed for added power capacity | Project is delayed or the provider loses the bid |
| Bottleneck supplier | Offers a scarce qualification or constrained component | Supply expands or customers substitute |

For each theme include the strongest supported indirect candidate when one
exists. Explain the alternative considered and why it was passed over. An
unfamiliar name is not necessarily neglected. Show attention as unknown until
a [dated peer comparison](discovery-p1.md#2-attention-gaps) supports a narrower claim.

**Accept when** a buyer's capital spending can lead to a less obvious equipment
supplier without a fabricated relationship. A candidate backed only by a news
mention stays private. If the link fails, show the theme without forcing a stock.

## 5. Thesis history

**Investor question** — Why did this matter originally, and what would change my mind?

Keep a dated case for each theme, company and economic claim. Record the first
known evidence, first proposal, review, first appearance in a brief and original
rationale. Carry forward the strongest evidence for and against it, unresolved
assumptions, invalidation condition, next observable milestone and review status.
Keep personal judgments and notes separate from shared factual evidence.

For each new milestone display the prior claim, new fact, supporting revision
and conclusion **stronger**, **weaker**, **mixed**, **unchanged** or **unknown**.
A supplier-specific withdrawal need not overturn the wider theme. Close a
disproven case with the reason. A later recovery must cite new evidence and
preserve the earlier failure.

**Accept when** a reviewer can reconstruct the case across two reporting cycles,
answer “what was known then?” and explain how today's conclusion differs.
A later import cannot appear at an earlier cutoff. Missing history, revoked
access and an unchanged case produce distinct responses. The current
[bounded timeline](v2-mcp.md) cannot by itself guarantee complete quarterly
history. Expose any truncation and verify the required periods.

## 6. Research brief

**Investor question** — Where should I spend the next hour?

Run the [same skill](discovery-interfaces.md#skill-catalog) for a scheduled
preview and an immediate request. Allow a chosen period and knowledge cutoff.
A first request works before any scheduled report. Label the baseline when no
compatible comparison exists. Never claim an idea is new to the owner then.

**B is the P0 baseline and fallback.** Rank eligible company cases globally
using [the deterministic order](discovery-mcp.md#deterministic-ranking-contract).
Suppress repeats and keep the first ten eligible cases for inspection.
Check corrections independently of rank. Select zero to two
distinct daily ideas with material change, support, counterargument and a
specific financial question. The weekly skill selects up to five themes.
These limits do not apply to corrections or first-approval notices.

**C is the target.** The agent may select, reorder or abstain using the same
eligible shortlist. Require exact citations and an explanation for changes.
Validate with code. On model failure use the deterministic B answer from the
same authorized data. Keep a valid abstention. Under missing authorization or
incomplete evidence show the gap and suppress routine delivery.

A brief includes the theme, company, change with dates, exposure path, risk,
next test, attention status, evidence cutoff and coverage. Hand off a short
question and exact permitted passages to [Codex Finance](discovery-mcp.md).
Show material corrections to previous briefs first, separately from new slots.
Group copies and repeated claims. New research delivery remains disabled until owner opt-in.

**Accept when** both triggers at the same cutoff and baseline produce the
same B shortlist and reasons even with no completed V2 runs. Every C selection
must be traceable to that shortlist and its permitted evidence. A complete quiet review says “No new idea met the evidence
requirements.” A failed review says “Review incomplete” and identifies the
missing coverage. Neither implies that the wider market was quiet. A request
to buy or sell receives the supporting facts, uncertainties and next checks
without a trading instruction.
