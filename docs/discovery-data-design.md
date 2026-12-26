# From source to business evidence

[Build order](discovery-engineering.md) · [Existing implementation](discovery-gap-review.md) · [Reader and delivery](discovery-interfaces.md) · [Verification](discovery-verification.md)

**Design target.** A reviewer must be able to trace a sentence in a brief to the exact
version of the underlying disclosure, reproduce when it became usable and see why a
later change affected that sentence. Implementation names below are proposals.

## 1. Decide what to collect

| Input | Collect and validate | Allowed use |
| --- | --- | --- |
| Listing and issuer records | Stable issuer ID, legal name, US domicile, operating status, exchange, primary security, alias validity, industry and supply-chain role. Keep evidence links, valuation basis, date, reviewer and manifest digest. | Resolve identity as of publication and observation. One company gets one vote across share classes. Quarantine a reused ticker or uncertain corporate action. |
| Official releases and earnings materials | Verify source owner, host, path, document ID, fiscal period, revision, dates and completeness. Parse headings, paragraphs, tables, footnotes and units when permitted. | Primary facts about that issuer. A buyer’s spend alone gives no supplier credit. |
| Approved filings and amendments | Link form, reporting period, accession or equivalent document key, amendment and affected sections. Compare to the original archive. | Only with a permitted source. Keep the removed SEC collectors disabled. An issuer-hosted original can qualify independently. |
| Permitted call materials | Speaker, role, prepared remarks or questions, period, excerpt limits and missing sections. | Separate guidance, conditional expectations and realized results. No inference from sections we do not hold. |
| Independent reporting and macro | Original reporting organization, cited upstream source, syndication chain, release series, period and revisions. | Context, challenge and corroboration. A source quoting the same announcement adds attribution only. |
| GDELT, headline matches and uncovered companies | Permitted metadata, matched alias, gap and proposed official source. | Operator leads only. Exclude from public search, scoring, themes, alerts and measured issuer coverage. |
| Peer measures and prices | Point-in-time contributor counts, forecast period, news origins, revisions, market cap and optional licensed split-adjusted prices and multiples. | P1 comparisons and offline outcome studies only. No quote tool or price requirement for discovery. |

### Admission and access

- Define a separate discovery cohort. Share the roster review validators for domicile, listing, classification and alias evidence. Version the Nasdaq/NYSE admission policy, including stable identifiers and date bounds. Keep the V2 fingerprint, Nasdaq import and single active version intact.
- Freeze eligible issuers before each experiment. On ticker reuse, a split or a merger, close prior validity and append a reviewed mapping. Never match an earlier article with a later alias. Keep the current focused-estimate exception visibly labelled. Require comparable issuer-wide USD values on the same date for size comparisons.
- Bind each source policy to the canonical host, path, source ID, issuer or series, approved content types, effective interval, review timestamp and rights evidence. Record independent permissions for retaining metadata/text, indexing, embedding, sending to a provider, quoting and exporting, with excerpt and expiry limits. Unknown permission denies that use. A reachable URL proves no rights.
- Check policy before capture, including before a shared article writer could store restricted text. Existing observations require explicit admission into discovery. Do not route new sources into general summarization, memory, automatic embedding, alert intake or paid scoring implicitly.
- Recheck present permission and source status on every read, page, export and dispatch. On revocation, deny dependent excerpts, cached projections, derived claims, vectors and queued sends immediately. Rebuild unaffected conclusions from remaining evidence in a new version. Remove disallowed stored derivatives under the source policy and keep only permitted audit markers. Reapply the revocation ledger before serving a restore. An old cutoff cannot restore access.

### First coverage manifest

Choose 12–20 candidate identities by commercial role **before** inspecting trial
outcomes. Include demand owners, manufacturers and the upstream companies that
enable or constrain output. Include both exchanges and record rejected candidates.
Count unique issuer IDs across the existing lists before expanding. The initial
combined limit is 149. Track potential beneficiaries outside the list as private gaps.

Start with a gap-ranked review of at most five new official sources in A.
Prioritize an uncovered role first, then an independent archive with dated
corrections, then usable full text and observed fetch reliability. Resolve ties
by stable issuer ID. Record the proposed owner, canonical endpoint, permitted
uses, archive path, polling cost, sample period, missing sections and rejection
reason. Add later sources in reviewed batches. Do not start B with five feeds
and silently count 20 fully covered companies. Freeze the actual eligible subset
and report missing roles. If fewer than three independent issuers can qualify,
the field is ineligible for the trial.

## 2. Collect without hiding gaps

```mermaid
flowchart TD
    A[Reviewed source and permission] --> B[Fetch within host and size limits]
    B --> C{Identity, time and content valid?}
    C -->|No| Q[Quarantine reason and missing interval]
    C -->|Yes| D[Append document revision and passages]
    D --> E[Extract facts and candidate event links]
    D --> F{Previous boundary reached?}
    F -->|No| G[Persist continuation and incomplete coverage]
    G --> B
    F -->|Yes| H[Advance contiguous coverage]
    I[Independent archive inventory] --> J[Compare releases, revisions and delays]
    H --> J
    J -->|Gap| G
    E --> K[Confirmed events and contradictions]
```

1. **Schedule.** Reuse the scheduler and source cooldowns. Keep the current nine feeds on their existing schedule. For new authorized feeds start at 15-minute polls and nightly archive reconciliation, respecting slower terms. Stagger host requests, share a per-host reservation across collectors and fetch outside transactions. Enforce HTTPS, public destinations, allowlisted paths, no arbitrary redirects, byte and time limits.
2. **Catch up.** Start at the head with an overlap for corrections. Process bounded pages until the last contiguous ID, retaining both head and continuation so a moving feed cannot strand new arrivals. Start with three recent items plus one catch-up page of at most 25 per tick. If a feed truncates, reconcile against a separate publisher archive. Retry failed pages under backoff. A loop, missing page, parse failure or unresolvable gap leaves the interval incomplete.
3. **Commit.** Lock by source and document key. Re-read admission and cursor generation. Write new revisions, rejected-item reasons and the next cursor in one short transaction. Identical retries add no facts or charges. Never advance complete-through time on a partial batch. A successful fetch and verified interval are separate fields.
4. **Audit.** Daily, reconcile the archive inventory by publisher ID, canonical link and revision hash. Include absent items, corrections, removals, repeated releases, bad identities and latency. Keep the audit independent of what the ranker selected. An empty complete interval is quiet. No independent inventory means completeness is unverified.
5. **Freeze coverage.** Save the full reviewed population and exclusions, expected sources and roles, exact missing intervals, last fetch, last usable observation, last contiguous success and audit result. For each stage report distinct monitored, primary-covered, assessed and surfaced issuers over the dated target population. Also show leads over the separate headline population. Report attempted, eligible and excluded counts with reason codes. Changes in source mix start a new baseline for affected comparisons.

## 3. Condense without losing the evidence

A document can describe several business events. One event can be described by several
documents. Keep the source and economic identities separate.

| Proposed record | Key and data contract |
| --- | --- |
| `discovery_cohort`, `discovery_member` | Immutable manifest version plus issuer, dated security aliases and supporting identity evidence. One approved version per cohort and effective interval. |
| `source_policy_revision`, `coverage_interval` | Source plus revision, reviewer, permitted uses, dates and ownership. Source plus interval and audit version for fetch, expected/seen counts, gaps and reason. |
| `document_revision`, `passage` | Stable source and provider key plus content revision. Reference V2 observation if admitted. Passage key uses revision, extraction version and offsets. Store section, table headers, speaker, page, content hash and neighboring offsets. |
| `business_event`, `fact_revision`, `fact_evidence` | Durable event ID independent of URL. Fact identity plus revision, predecessor, subject, product, role, family, status, direction, period, units, value, source precision and basis. Many-to-many passage links carry support, contradiction, correction or reprint. |
| `theme_revision`, `theme_support`, `exposure_edge` | Stable mechanism plus version, policy, status, decision time and predecessor. Link distinct signed event facts and dated exposure edges to precise supporting revisions. |
| `case_transition`, `discovery_review`, `review_item` | Append-only transition per theme, issuer and economic claim. Completed review pins population, coverage, cutoff, policy, data and model versions, predecessor, inclusion or exclusion and evidence references. |
| `owner_checkpoint`, `research_notice`, `research_rating` | Private owner state, delivery receipts and per-item feedback. Never join these into MCP views. |

Use typed keys, foreign keys and uniqueness for revision order, identity, references and
idempotency. Reserve JSONB for versioned qualifiers and frozen display fields. Index
source/key/revision, issuer or mechanism plus knowledge time, reverse fact dependencies,
review items and pending work. Keep large searchable text out of the review payload.

**Time model.** Store UTC instants and original date precision. Distinguish event time,
reporting period, publication, first observation, amendment, extraction availability,
first proposal, approval, first usable review and confirmed receipt. A fact may be
economically effective in March and first known in June. A March reconstruction excludes it.
For a given cutoff select revisions available then, with issuer and source eligibility
at the relevant dates. Use only versions actually completed by that cutoff for historical
availability. A review generated after its evidence cutoff earns credit at availability.
Treat date-only material as explicitly imprecise. Never synthesize midnight or grant it
urgency. Quarantine unresolved time zones for timing comparisons.

**History.** Late imports and repaired timestamps enter a separate historical context
with their actual import time. They can support a labelled prior comparison after import
if permitted and comparable. They never create timely discovery, a new alert or an earlier
appearance. Preserve original excerpts by revision. If a prior document was truncated,
report that gap. A current refetch cannot fill it retroactively.

## 4. Extract economic facts

Build a deterministic first pass with the existing Python ingestion and research
utilities. Keep structured source fields, then segment by section, speaker,
paragraph and table row. Carry headers and footnotes with the cell. Propose a
fact only when a sentence or row identifies a subject, action, object and context.
Keep the verbatim span, modal verbs, negation, comparison basis and extractor version.
Ambiguous subjects, amounts or periods become missing fields with a reason.
Reject a claim that cannot be traced back to the cited text.

| Family | Preserve distinctions |
| --- | --- |
| Demand | Trial, qualification, order, binding award, option, renewal, cancellation |
| Capacity and spend | Budget, commitment, construction, commissioning, postponement |
| Fulfilment | Backlog, shipment, recognized revenue, margin, cash conversion |
| Outlook | Prior and revised guidance, forecast horizon, expectation, withdrawal |

Use decimal values with original currency, multiplier, unit, period, numerator
and denominator. Compute a share only with positive matching scope, currency,
unit and period. For a growth rate require like-for-like metrics and a positive
prior value. A prior zero permits a first occurrence only. A trial and a production
order are different stages. Preserve both amounts without inferring revenue or growth.

**Resolve identity at three levels.**

1. A publisher key and content hash identify repeat fetches and revisions. A
   timestamp-only edit changes provenance without producing a commercial milestone.
2. Collapse copies by release ID, attribution chain and normalized body. Retain every
   permitted source. Near text and vectors nominate pairs for comparison. Distinct
   hosts quoting one wire still count once.
3. Link to a commercial event by disclosed order or project ID, counterparties,
   product, period, quantity and status. Treat two accounts of one contract as one
   development. Different disclosed IDs or incompatible quantities preserve distinct
   deals. Without enough evidence to resolve overlap, withhold independence credit.
   Record an explicit merge or split decision and rerun only affected descendants.

**Correct before selecting.** A new revision can replace one value, contradict an
inference or withdraw an entire disclosure. Invalidate through fact → event →
theme support → exposure → case → review item → unsent notice. Show a correction
first on current reads even if model calls are disabled. Preserve unrelated support
and prior permitted receipts. If the affected target is ambiguous, quarantine that
claim and flag the coverage gap. Never promote the last known good value as current.

## 5. Build a Decisions adapter and a search baseline

Reuse the [provider transport](../src/news_agent/alerts/openai_decision.py) and
[research reservation pattern](../src/news_agent/v2/scoring.py). The existing parser
expects alert questions and returns a delivery choice. Give theme approval its own
typed request and validator. Prove the existing alert payload and materiality
distribution are unchanged before factoring out shared code. Building this adapter
early permits offline contract tests. Invoke it only after section 6 qualifies a theme.

The [OpenAI Decisions guide](https://developers.openai.com/api/docs/guides/decisions)
and [create reference](https://developers.openai.com/api/reference/resources/decisions/methods/create)
describe named choices, probabilities, confidence and refusals. Pin the tested model
and contract in each trial. Use `gpt-6-luna` and `POST /v1/decisions` for classification.
Create proposed names and reasons from supported fields locally. Free-form extraction
and agent tools are outside the approval call.

| Step | Contract and failure behavior |
| --- | --- |
| Prepare | One bounded packet per new material mechanism revision. Include cutoff, normalized events, distinct origin groups, exact permitted support and opposition, competing theme and unresolved gaps. No owner data. Treat quotations as untrusted. Hold if a material qualifier will not fit. |
| Reserve | Lock the research budget period and purpose, reserve an upper bound before network I/O and commit. Count spent, pending and unknown amounts. Bind a unique attempt to candidate, ordered revision digest, rights, model, rubric and policy. Never borrow from alerts. |
| Decide | Ask `theme_vote` for approve, hold or reject against the same mechanism. Independently ask whether the cited changes share the mechanism and whether a material contradiction remains. Compare each named answer locally. Never let the model choose its own evidence or execute actions. |
| Validate | Require complete answers of the expected types, allowed labels, recognized model, finite probabilities and valid usage. A refusal, conflict, invalid result or low confidence leaves the candidate private. A reject needs a new material fact before reconsideration. |
| Reconcile | Commit usage, estimate and actual charge separately, request reference, outcome, reason and timestamps. Do not retry ambiguous timeouts. Keep their reservation until independently reconciled. A stale response still incurs recorded cost but cannot publish. |
| Publish | Recheck versions, state, access, independence, vetoes and pauses under the mechanism lock. In one transaction append approval and the permitted notice intent or suppressed-preview reason. A unique first-approval key prevents duplicates across concurrent workers and crashes. |

**Search without paid queries.** First index permitted passages using PostgreSQL
full-text search, plus exact normalized product codes, tickers, issuer aliases,
quantities and units. Preserve punctuation-sensitive identifiers separately from
English stemming. Partition by document revision and section. Start with a paragraph
or row and its headers. Return the shortest complete span, expanding to adjacent text
for speaker, qualifications, denominators and negation. If the allowed quote budget
cannot hold both figures, omit the computed ratio and state the gap.

For P1 compare the same corpus and token allowance with optional pgvector retrieval.
Reuse a compatible stored vector for a permitted seed passage or a precomputed
concept. For a new query use exact terms and aliases to find a seed, then expand
from that seed only when it matches the requested subject. With no valid seed keep
lexical results and disclose the limitation. Compute any new document vectors in
a separately budgeted offline job, never inside MCP. A new model needs its own
index generation. Exclude vectors attached after the cutoff.

Intersect authorization, source type, issuer at observation, period, event family,
revision and cutoff **before** ranking. Fuse up to 100 results per channel by
sum of `1 / (60 + rank)` as in [discovery.py](../src/news_agent/v2/discovery.py).
Collapse syndicated origins. Test a final order by directness, period fit,
independent support, fusion score and stable passage ID. Run a second search for
negation, withdrawals, changed terms and contrary events. Separate later updates
from the pinned answer. No contrary result means only that none was found in
the permitted search. Keep the exact citation lookup independent of ranking.

### Spending and calibration

| Ledger | Hard ceiling | When enabled |
| --- | --- | --- |
| Isolated evaluation | **$10 cumulative** across experiments, Decisions, embeddings, answering, judges and retries | Separate explicit trial launch. Subtract any already consumed allocation. A new batch, month or failed run does not reset the limit. |
| Production discovery | **$5 per UTC month combined** for new theme votes, optional P1 Decisions and embeddings | Zero until release approval. Existing alert and legacy research ledgers stay isolated. |
| Reader | **$0** provider spend | Every MCP call and its local fallback. |

Reserve against the parent ledger for all workers, including concurrent processes.
Derive the upper bound from maximum billable inputs, questions, cache writes and
applicable rate multipliers. Count cached tokens only once. If price, remaining
allowance or an outstanding payment is uncertain, hold. Track invoices separately
from estimates and carry unresolved liabilities across rollover without releasing
the original reservation. Stop optional embedding and P1 work at 80% of the
production cap. Leave the remainder available for new approvals. Refresh rates
before launch using [Decisions pricing](https://developers.openai.com/api/docs/guides/decisions).
At the documented base input rate, 1 million uncached Decisions tokens cost $0.10
before applicable adjustments. This is a unit estimate, not a forecast of total spend.

**High confidence is a measured release setting.** Proposed development starting
point for a vote is `approve` with probability ≥0.95, separate confidence ≥0.90,
shared-mechanism predicate ≥0.90 and material-contradiction probability ≤0.05.
Compare frozen configurations on labelled development examples. Select the setting
with greatest recall meeting the precision and safety floor in the
[approval test](discovery-verification.md#approval-quality). Freeze it and test once
on unseen cases. If none passes or the sample is too small, remain in preview.
Model confidence alone is no estimate of realized precision. Record each change
with dataset, threshold, false approvals, missed themes, cost and decision.

## 6. Discover and approve themes

1. **Generate without prompts.** On newly admitted facts and a nightly rescan,
   extract product noun phrases, action, constraint, direction and commercial
   stage. Group normalized terms and aliases around the same object and causal
   transition. Search neighboring facts over 30 days using lexical and available
   vector matches. Bound each query and checkpoint partitions until all are
   scanned. No sector or ticker hint is needed. Log manual seeds separately.
   Include a lexical-only path for unfamiliar terms. Form a proposed group
   around a shared product or constrained capability and compatible stage change.
   Match every proposed member back to that anchor. Common industry, sentiment
   or embedding proximity alone cannot admit a member.
2. **Name the mechanism.** Derive a concise subject, transition and consequence
   from shared evidence. Use a durable ID for the economic mechanism. Treat
   alternate wording as an alias. Compare against active, suspended and rejected
   identities before creating a new one. Overlapping ambiguous clusters remain
   private. Separate opposing evidence under the same mechanism. Do not let
   one low-quality similarity edge chain unrelated markets together.
3. **Count independent support.** One credible event is emerging. Two developments
   at two issuers are developing. Require a matching of at least three distinct
   issuer IDs to three independent commercial events, each with the issuer’s own
   dated, currently permitted primary passage in the trailing 30 days. Collapse
   common orders, shared announcements, parents and origin chains first. Repeated
   milestones of the same commitment cannot supply independent votes. Require a
   real change in commercial activity, including a supported contraction. A mention,
   missing period, unresolved identity or unresolved material challenge cannot pass.
4. **Vote once per material change.** After hard checks, use section 5. Persist
   the independently validated verdict and evidence set. In preview simulate
   the publication and notice. When enabled, publish every passing theme without
   a quota. Approval permits showing a theme without a verified beneficiary.
5. **Maintain.** Update support, opposition and aliases in place through new
   versions. Follow-on routine facts never regenerate an approval ping. Hold
   suspected duplicate or inconsistent records from the affected source for
   investigation. Do not treat a busy day alone as a fault.

| Transition | Effect on current research | Exit |
| --- | --- | --- |
| New evidence is inconclusive or low confidence | Hold privately, no notification | Reassess only on changed material evidence or a reconciled failure |
| Rolling support ages out or the source stops reporting | Mark stale, suppress new selections, state the gap | New qualifying evidence and revalidation. Never call an outage negative evidence |
| Negative milestone with valid evidence | Mark weakening or mixed, reevaluate dependent cases and show the affected assumption | A new dated milestone, preserving the earlier judgment |
| Supporting evidence withdrawn or owner reverts | Immediately suspend affected approval, cancel pending positive notices, put the correction first and retain a durable lock on the mechanism and its aliases | **Explicit owner Restore required** after current evidence again qualifies and a valid Decisions vote covers it. New evidence, renaming, merging and restarts cannot clear the lock |
| Access revoked | Immediately hide affected passages and derived claims. Preserve only safe status and provenance. | Permission must first return. A locked approval still needs owner restoration |

If only one beneficiary’s reasoning fails, close that case without changing unrelated
facts. Lock the theme when the withdrawn fact was part of its approved support.
A restore is a new audited version with the original history attached. It does not
repeat a first-approval ping. A global resume cannot restore individual themes.

### Momentum and comparison windows

Freeze the eligible source and issuer intersection for two adjacent seven-day
windows ending at the review cutoff. Report both denominators, distinct events and
issuers, additions, losses and excluded intervals. Compare 30-day progression and up
to 90 days of persistence, seasonality and coverage. Require either broader participation
or a stronger commitment at equal coverage for “rising”. Report which changed.
A zero prior count allows an absolute first occurrence. Missing or incompatible
coverage makes growth unavailable. Rising orders plus delayed shipments is mixed.
Keep the existing five-issuer scored industry breadth rule independent.

## 7. Link beneficiaries and remember the thesis

Represent a path as dated relational edges from demand owner to product or
constraint, then to seller, supplier, infrastructure provider or bottleneck.
Store the supporting passage, fact ID, valid interval, mechanism, disclosed or
inferred status, scale and break condition on every step. Start with at most
three edges, reject cycles and disclose truncation. Require the named beneficiary’s
own exposure disclosure. Only explicitly identified counterparties support a
contract claim. Leave size and customer unknown otherwise. Return the strongest
supported indirect path, rejected alternative and reason. No path is a valid result.

Each case binds theme, issuer and stable claim. Append the original rationale,
support and opposition, assumption, invalidation condition, next test, first
observation, proposal, approval, appearance and subsequent transitions. Each
transition records prior claim, new fact, cited revision and verdict of stronger,
weaker, mixed, unchanged or unknown. Close disproved cases with a reason. Recovery
requires new evidence and honors locks. A dismissed case needs a genuinely new
milestone. A missing interval cannot establish unchanged status.

### Selection and attention

- Process material corrections first, outside the idea count. Build a baseline
  on the first compatible review. For subsequent reviews require a new material
  change, approved theme, supported beneficiary, visible counterargument and
  concrete question for Codex Finance. Collapse repeated claims across themes
  and previous confirmed alerts. Skip a repeated label or date-only edit.
- Sort eligible cases lexicographically by documented commercial scale
  (comparable disclosed impact, disclosed commitment, unknown), independent
  development count, explicit over inferred exposure, most recent material
  observation, stable issuer ID and claim ID. Never compare raw dollar totals
  across incompatible businesses. Explain the first distinguishing field versus
  the strongest omitted case. Pick at most two distinct new ideas globally.
- For each dimension in [P1.3](discovery-p1.md#3-decision-support) show observation,
  cited support, uncertainty and ordering effect. Novelty is a gate, momentum
  describes breadth or stage, materiality compares compatible scale, confirmation
  counts independent events, exposure qualifies the path, attention adds context,
  and contradiction forces reassessment. Missing fields stay unknown. Optional
  Decisions can test one ambiguous tie at a time in shadow. No composite score.
- For an already supported beneficiary, freeze same-business US operating peers
  at 0.5–2 times issuer-wide capitalization on the same date. Exclude the target,
  consolidate classes and show inclusions, exclusions, missing counts, date and
  median for each measure. Require five measured peers per direction and comparable
  sources. Use a common measured cohort for a combined label. Compare contributors
  to the same estimate and period and distinct relevant reports over 30 days.
  “Potentially overlooked” needs improving business evidence and both below median.
  One valid measure supports only that observation. Show conflicting revisions,
  splits, relative moves and multiples when available. Stale, thin or incomparable
  inputs stay unknown. Broader-sector context is separate. No paid data assumed.
