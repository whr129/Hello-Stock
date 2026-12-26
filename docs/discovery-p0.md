# P0 · Find the development and remember the case

[Product plan](opportunity-discovery.md) · [P1](discovery-p1.md) · [Codex tasks](discovery-mcp.md) · [Evaluation](discovery-pilot.md)

**Done means** the investor can start with no ticker, inspect an emerging theme,
follow the evidence to a company and return months later to learn what changed.
Each section describes proposed behavior and a test the engineering team can
demonstrate. An optical example alone does not complete P0.

## 1. Coverage and source quality

**Investor question** — Which parts of the US market did you actually check?

Show the dated universe, reporting period, active sources, last successful
observation and missing intervals. Count issuers monitored for headlines,
issuers with verified primary coverage, issuers assessed and companies surfaced
separately. Give the denominator for each count and the reason for exclusions.
A successful poll that returned an old release cannot prove timely capture.

Start with a separately reviewed group spanning Nasdaq and NYSE. Include demand
owners, manufacturers and upstream suppliers. Use the same identity, domicile
and share-class standards as the [roster review](v2-data.md#evidence-review).
NYSE support requires a change to the current Nasdaq-only eligibility rules.
Version that decision. Do not silently add companies to the current experiment.

| Source | What it can establish | Product requirement |
| --- | --- | --- |
| Issuer releases, earnings materials and approved filings | What the company disclosed, including revisions | Verify issuer, original document, publication precision, rights to retain and quote, and usable passages. |
| Permitted call transcripts | Management's wording, expectations and qualifications | Identify speaker, period and original source. Keep expectations separate from reported results. Flag excerpts and missing sections. |
| Independent reporting and public macro sources | Context, corroboration and potential new directions | Attribute the claim. Do not infer a supplier contract from a customer or economy-wide announcement. |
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

Record the issuer, role, product or segment, event, status, relevant period and
direction. Preserve quantities, currency, units, comparable prior value and
denominator when stated. Link each fact to the source, exact passage and
revision. Distinguish the date of the business event, publication, first
observation, correction and first use in research. Preserve date uncertainty.

| Event family | Distinctions the reader needs |
| --- | --- |
| Demand | Trial, qualification, purchase order, binding award, option, renewal or cancellation |
| Capacity and spending | Announced budget, committed spend, construction, commissioning or delay |
| Fulfilment | Backlog, shipments, recognized revenue, margin and cash conversion |
| Outlook | Prior and revised guidance, forecast period, management expectation or withdrawal |

Treat a syndicated release as one underlying development and retain its
attributions. Separate genuinely independent reporting from independent
commercial events. Buyer and seller accounts of a single order still describe
one order. Similar wording or an identical headline alone cannot merge two deals.
A correction supersedes the affected fact. A date edit carries no new substance.

**Accept when** ten copies of one award count once, a different award on the
same day survives, and a correction changes the current view without changing
what was known earlier. A $12m order cannot become $12m of revenue. Trial and
production orders in the [example](opportunity-discovery.md#example-research-brief)
cannot support a like-for-like growth percentage. A missing denominator blocks
a share calculation.

## 3. Theme discovery

**Investor question** — What is gaining commercial traction before I know what to search for?

Scan across the covered companies for related changes in products, spending or
constraints. Propose a specific claim such as “optical testing is moving into
volume production.” A broad industry label or a recurring phrase is insufficient.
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

| Stage | Evidence needed | Investor experience |
| --- | --- | --- |
| Emerging | One credible, new business development | Retain privately and identify what would confirm it. |
| Developing | At least two independent developments from two different issuers within 30 days | Test the approval policy. Keep uncertain candidates private. |
| Approved | At least three independent business events from three distinct issuers with their own primary disclosures within 30 days, plus a high-confidence Decisions approval | Publish to the private research reader. Once delivery is enabled, notify the owner once per new theme. |
| Ready to research | An approved, published theme, fresh material change and a beneficiary meeting section 4 | Eligible for the daily shortlist with the next research question. |
| Weakening | Negative evidence challenges a prior assumption | Identify the affected claim and reassess related companies. A correction can bypass the new-idea criteria. |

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

Follow spending from the buyer to a product, supplier, enabling infrastructure
or scarce capability. For each step show the evidence, date and whether the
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

Select zero to two new ideas across the entire daily review. This limit applies
only to the brief. It never caps new theme notices. Require a material
change since the previous compatible review, the support above and a specific
financial question. On first observation establish the baseline and label it.
Prioritize commercial scale, independent confirmation and clarity of exposure.
Break ties by most recently observed material change, then stable issuer identity.
Explain why each item was selected. Keep the strongest counterargument visible.

A brief includes the theme, company, change with dates, exposure path, risk,
next test, attention status, evidence cutoff and coverage. Hand off a short
question and exact permitted passages to [Codex Finance](discovery-mcp.md).
Show material corrections to previous briefs first, separately from new slots.
Group copies and repeated claims. Send nothing during the private pilot.

**Accept when** the same evidence produces a reproducible shortlist and
explanation. A complete quiet review says “No new idea met the evidence
requirements.” A failed review says “Review incomplete” and identifies the
missing coverage. Neither implies that the wider market was quiet. A request
to buy or sell receives the supporting facts, uncertainties and next checks
without a trading instruction.
