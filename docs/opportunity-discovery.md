# Hello Stock product plan

**P0 and P1 requirements** · [P0 discovery](discovery-p0.md) · [P1 research and delivery](discovery-p1.md) · [Codex and MCP](discovery-mcp.md) · [Evaluation](discovery-pilot.md) · [Engineering plan](discovery-engineering.md)

**Owner revision to PR #50.** Automatic approval requires three independent
developments from three issuers plus a high-confidence OpenAI Decisions vote
under the [evidence rules](discovery-p0.md#how-a-theme-progresses). Once the owner enables
delivery, send one private Telegram notice per new approval, with no daily
research message ceiling. Keep low-confidence candidates private. Allow the owner
to revert an approval or pause automation. Supporting withdrawals and owner
reverts both require explicit owner restoration. The two daily ideas and five weekly
themes limit the size of those summaries. Existing immediate alerts keep their
own policy. This document changes no live settings.

> What changed in the US economy this month, which less obvious companies stand
> to benefit, and what evidence would make me change my mind?

Build a standing research service for one investor who has time to investigate
one or two ideas a day. It should find developments the investor did not think
to search for, remember the original case and surface the next fact that changes
it. **Success means the investor receives useful, supported developments promptly
and can track whether the business thesis and market trend hold up within the
research budget.**

Hello Stock follows events across time. Codex Finance examines the business,
competitors, valuation and alternative explanations. The investor decides what
to investigate and how to act. The product makes no trade recommendations.

**First decision** — Run 20 trading sessions against an independently reviewed
event and theme census. Measure precision, missed developments and delay from
complete evidence to discovery. Require at least 60% useful selections, fewer
than 10% repeats and the [approval, evidence, safety and budget checks](discovery-pilot.md#scorecard).
Passing earns a second industry trial. Codex Finance remains an optional research
client and is outside the evaluation comparison.

Keep theme regression tests and chronological replays for every change. Check
later company disclosures and 30/90/180-day market outcomes for the original
approved baskets. After opt-in, report weekly quality and monthly mature
outcomes in Telegram using the [monitoring design](discovery-monitoring.md).
Pending outcomes remain visible without a success or failure label.

## How discovery works

**Articles → events → themes → companies.** Store each fact on the event
with its own citation. Group reprints and accounts of the same commitment
before counting evidence. A generative model proposes themes across related
events. The scheduler verifies independent support, then asks Decisions
whether the proposal qualifies. Industry comes from each company's dated
record. [Data design and deduplication](discovery-data-design.md#deduplication)

**Request → skill → MCP → report.** Scheduled and on-demand requests use
[the same five skills](discovery-interfaces.md#skill-catalog). Each can read
the dated evidence directly. Ranking B supplies a reproducible shortlist and
a complete fallback brief. Ranking C lets the agent select and explain cases
from that list after it passes a paired evaluation. Follow-ups can revisit
the exact citations even if the current conclusion has changed.

## What a good week looks like

| Moment | Investor experience |
| --- | --- |
| A new theme qualifies | Once opted in, see the mechanism, why it qualified, the strongest challenge and how to undo it. Reprints and routine updates produce no new approval message. |
| Monday morning | Request a fresh brief or receive one at the scheduled cutoff. See at most two new ideas across all industries, the evidence cutoff and any coverage gaps. A quiet day can be empty. |
| During research | Ask why a supplier matters. Follow the product from end demand to an order. Inspect the exact passage, the weakest link in the inference and contrary evidence. |
| After earnings | Reopen an idea from months ago. See which assumption changed, what is still unknown and which milestone would settle it. |
| At the weekend | Ask for up to five themes across the covered US market over 30 days. Compare breadth, commercial progress, potential beneficiaries and reasons to doubt each. Show fewer when evidence runs out. |
| Weekly quality review | See source gaps, discovery precision, missed corrections, ranking B/C results and spending with their sample counts. |
| First weekly report after month end | See the monthly mature theme cohorts, commercial confirmation and relative market outcomes. Unripe horizons stay pending. |
| When a case breaks | See the withdrawal or cancellation before a fresh positive idea. Preserve what was known at the time and explain why the prior conclusion changed. |

### Example research brief

> **Optical testing · Supplier B moved from trials to production orders**
>
> *Fictional companies and figures, as of May 9.*
>
> **What changed** — On May 6, module maker A reported its first volume shipments.
> On May 9, test equipment supplier B disclosed $12m in production orders.
> Last quarter B had reported only $3m in trial orders.
>
> **Why B?** Testing demand may be moving into factories. B reports orders for
> the same class of modules. Neither company identifies the other as a customer
> or vendor.
>
> **Why hesitate?** One installation could explain the orders. Orders can be
> cancelled. Analyst coverage is unknown.
>
> **Ask Codex Finance** — How much of B's backlog converts to revenue next
> quarter, at what margin, and what growth does today's valuation already assume?
>
> **Inspect evidence** — A's May 6 release, B's May 9 release and B's prior-quarter
> comparison.

With only A and B, this is a **private evidence preview**. It cannot produce
a published theme or a new selection. In the separate positive test, a third
issuer C independently discloses its own production milestone on May 10 and
the model approves. Neither case establishes a contract between A and B.

On May 12 the supplier withdraws the figure. The next view leads with
**“B withdrew the $12m order figure. Production demand at B is unconfirmed.
A's shipments still stand. Check B's corrected order disclosure.”** A correction
suspends the theme pending revalidation and explicit Restore. Unaffected
events remain available.

## P0 and P1 priorities

P0 is the complete private discovery and research experience. P1 improves how
well it finds less obvious ideas, how quickly an investor can revisit them and
when it deserves to interrupt the investor. The examples and thresholds below
are proposals. This plan changes no production settings.

| Priority | Investor outcome | Detailed requirements |
| --- | --- | --- |
| P0 | Know what is actually covered on Nasdaq and NYSE, including gaps | [1. Coverage and source quality](discovery-p0.md#1-coverage-and-source-quality) |
| P0 | Count each development once across rewritten stories and preserve corrections | [2. Business events](discovery-p0.md#2-business-events) · [Hybrid deduplication](discovery-data-design.md#deduplication) |
| P0 | Discover emerging and weakening themes without entering a ticker | [3. Theme discovery](discovery-p0.md#3-theme-discovery) |
| P0 | Identify direct and indirect beneficiaries and challenge the link | [4. Beneficiaries](discovery-p0.md#4-beneficiaries) |
| P0 | Remember each thesis, its evidence, risks and next test | [5. Thesis history](discovery-p0.md#5-thesis-history) |
| P0 | Rank current or historical changes on demand and hand the evidence to Codex | [6. Research brief](discovery-p0.md#6-research-brief) |
| P1 | Retrieve precise passages even when companies use different terminology | [1. Evidence retrieval](discovery-p1.md#1-evidence-retrieval) |
| P1 | Assess whether a beneficiary gets relatively little attention | [2. Attention gaps](discovery-p1.md#2-attention-gaps) |
| P1 | Understand why a development deserves attention and what argues against it | [3. Decision support](discovery-p1.md#3-decision-support) |
| P1 | See changes since a specific review and revisit prior assumptions | [4. Research follow-ups](discovery-p1.md#4-research-follow-ups) |
| P1 | Receive selective private Telegram updates and rate their usefulness | [5. Delivery and feedback](discovery-p1.md#5-delivery-and-feedback) |

## Why start with coverage

The earlier five-stock exercise found older earnings evidence after the themes
and companies were known. None of the five belonged to the six-company ranking
pilot. Historical search was promising. We still lack proof of earlier automatic
discovery, lower total cost or superior returns.

The [current V2 setup](v2-data.md#coverage-policy) screens 100 names, collects
nine direct feeds and ranks six issuers. One [24-hour audit](../reports/eval/data-infrastructure-20261225.md#what-the-live-pipeline-delivered)
recorded 2,819 discovery leads and just one original issuer release. An investor
needs to know which claims we can verify before a ranking is useful.

### Two production groups

Use one dated company list. Each issuer has exactly one coverage status.

| Status | Starting split from the V2 list | What the product does |
| --- | ---: | --- |
| Verified coverage | 9 with direct feeds, subject to source review | Collect original disclosures, extract events and assess eligible changes. |
| Discovery only | 91 remaining names | Screen headlines and flag missing sources. Keep bare leads private. |

Screen headlines across both groups. The six-company benchmark and the
optical trial are frozen evaluation selections. Neither determines production
coverage. [Headline handling](discovery-data-design.md#headline-handling)
explains how a lead can identify a new source. Across both groups, selected
publisher articles can establish attributed developments when permitted.
They cannot confer verified coverage or substitute for primary approval evidence.

## Release sequence

| Milestone | What to deliver | Decision before advancing |
| --- | --- | --- |
| A · Walkthrough | Demonstrate one full lifecycle in optical networking and test equipment. | Can a reviewer reproduce every claim and see a reversal without hindsight? |
| B · Private P0 | Exercise all six P0 requirements in one field with buyers and suppliers across both exchanges. Include the [seven read-only MCP tools](discovery-mcp.md#p0-research-tasks). | Verify sources and history. Run the [20-session census pilot](discovery-pilot.md#prospective-discovery-trial), retain regression results and track mature outcomes. |
| C · Broader discovery | Repeat in grid equipment, then energy infrastructure including LNG and nuclear fuel. Test all covered industries together, with an additional unseen industry. | Require useful discoveries with no supplied sector, theme or ticker. Expand toward 200–500 reviewed issuers in stages as source access and cost allow. |
| D · P1 research | Compare passage retrieval, peer attention, decision explanations and dated changes individually against the frozen P0 experience. | Keep only improvements that pass their [individual tests](discovery-pilot.md#p1-comparisons). Do not tune on the final test period. |
| E · Opt-in delivery | Preview the approved experience privately, including failures, corrections and quiet days. | Require the [release review](discovery-pilot.md#delivery-and-longer-term-outcomes) and explicit owner opt-in. |

For the first trial select 12–20 optical issuers across the supply chain from
the same list, reviewing additional sources as needed. Keep the
combined live company count below 150 until an expansion passes review.
The 200–500 range is a later conditional target, never a launch minimum.
The first private release covers one field. P0 is complete once we also test
discovery across industries in C. P1 research can proceed against frozen
examples after B without changing an active comparison. Delivery depends on
a successful broader test and a separate review. A failed experiment leaves
existing Telegram, alerts, research, administration and memory available.

### Dependencies and fallback decisions

| If this is missing | What can still ship privately | What waits |
| --- | --- | --- |
| Rights to a filing or transcript | Approved releases and an explicit coverage gap | Claims or comparisons that rely on the missing document |
| Reliable historical periods | Current observations, exact citations and a baseline for future comparisons | Claims of acceleration or earlier discovery |
| Adequate peer data | Beneficiary evidence and a named research question | The “potentially overlooked” label |
| Proposal model unavailable | Existing themes, evidence and corrections | New proposals. Retain changed groups for a later batch. |
| Missing or incompatible vectors | Exact identifiers, full-text matching, corrections and existing alerts | Recheck unresolved matches when permitted vectors return. Withhold unproven independent support. |
| Decisions approval unavailable | P0 hybrid deduplication, existing permitted themes, evidence, corrections and private proposals | New automatic approvals. |
| Ranking C unavailable or over budget | B renders the same authorized shortlist without paid calls | Model selection and explanation |
| Missing permission or incomplete evidence | Show permitted corrections and coverage gaps | Affected claims and routine delivery, including B fallback |
| Remote access or Telegram approval | Local read-only review and a permitted evidence export | Remote connection and outbound delivery, each under its own review |

## First engineering milestone

**Current decision** — Keep discovery in private preview. The
[offline walkthrough and evidence](../reports/eval/discovery-cloud-run.md)
cover the fictional optical case. No real discovery, savings or investment
outcome has been established. Keep the following as repeatable acceptance checks.

Use isolated evidence and keep V2 outputs as a control.
Demonstrate the new reads and report skills with zero prior research runs.
No remote connection, production write, model spend or Telegram send is needed.

1. Map the candidate buyers and suppliers to dated identities, exchanges,
   verified sources and missing history. Propose up to five additional feeds
   based on the biggest coverage gaps. Keep the six-company benchmark offline.
2. Preserve the May 6 lead, May 9 two-issuer hold and May 12 supplier withdrawal.
   Run a separate branch with C on May 10 and a fixture approval. Reopen both
   prior views and recover their permitted sources. A fixture is no proof of live quality.
3. Repeat with unfamiliar names and vocabulary, no ticker prompt, syndicated
   copies, a late import, a lost source and an outage. Verify both positive
   results and abstentions against [P0 acceptance checks](discovery-p0.md).
4. Hand back the coverage map, previews, cited Codex handoff, failures, cost
   estimate and live pilot blockers. The engineering proposal should identify
   reusable capabilities and any necessary changes to the [current system](architecture.md).

The product owner reviews source rights, the company set, approval policy,
budget and launch decisions. Individual qualifying themes need no human vote.
Engineering owns the implementation, tests,
operational safeguards and rollback. The investor judges usefulness. In this
single-user pilot the owner and investor may be the same person. Record any
prior exposure when judging novelty.

## Outside P0 and P1

Defer trading, portfolio management, a general dashboard, a universal stock
score, autonomous policy changes and multi-user access. Leave valuation models
and deep financial research to Codex Finance. Lower token expenditure is a
secondary benefit. Do not revive retired news recaps, watchlists, standalone
quote commands or topic personalization.
