# Discovery data design

[Engineering plan](discovery-engineering.md) · [Current V2](architecture.md) · [Readers](discovery-interfaces.md) · [Verification](discovery-verification.md)

**Proposed design.** Keep four business entities in PostgreSQL. Articles preserve
what a source said. Events describe what changed. Themes connect independent
developments. Companies identify participants and potential beneficiaries.

```mermaid
flowchart LR
    A[Articles] -->|Extract cited fields| D[Hybrid matching and structured rules]
    D --> E[Events]
    E -->|Propose and verify| T[Themes]
    E -->|Participants| C[Companies]
    T -->|Exposure| C
    S[Shared search] -.-> D
    S -.-> T
    S -.-> C
```

**A fact is a cited field on an event.** The scheduler can correct one field
without discarding other evidence or managing a separate fact lifecycle.

## At a glance

| Stored state | Allowed values | Computed when needed |
| --- | --- | --- |
| Event validity | `active`, `withdrawn` | Independent sources, issuer confirmation, conflicts and age |
| Theme publication | `candidate`, `approved`, `suspended` | Support count, momentum, freshness and eligibility for a brief |

[Deduplication](#deduplication) · [Model responsibilities](#5-models-and-search) · [Theme approval](#6-discover-and-approve-themes)

## 1. Decide what to collect

| Source | What it establishes |
| --- | --- |
| Issuer releases and earnings | The issuer’s own activity. Verify owner, host, document ID, revision, dates, completeness and period. |
| Approved filings and amendments | Original terms and revised sections. Check accession or equivalent against the archive. Keep removed SEC collectors disabled. |
| Permitted call materials | Speaker, role, expectations and results. Distinguish prepared remarks from questions. Flag missing sections. |
| Independent reporting and macro releases | Attributed developments and contrary evidence. Track original reporting organization, upstream sources, period and revisions. |
| Headline feeds | Private leads. Never count a headline as evidence or verified coverage. |
| Peer measures and prices | Dated P1 comparisons and offline evaluation. Discovery and MCP need no market quotes. |

### Admission and access

- **Companies.** One dated Nasdaq/NYSE roster under 150 US-domiciled operating
  issuers. Start with [20 subject to verification and 80 without direct feeds](opportunity-discovery.md#two-production-groups).
  Reuse issuer ID, domicile, listing, security, industry and alias validation.
  One vote per issuer across share classes. Version corporate actions, reject
  ambiguous mappings and preserve V2 fingerprints. Label estimates and use
  same-date issuer-wide USD values for size comparisons.
- **Sources.** Record the owner, source ID, canonical host and path, type, dates
  and evidence of rights. Check permission separately for fetching, storing,
  indexing, embedding, sending to models, quoting and exporting. Deny unknown
  uses. Enforce expiry and excerpt limits. Admit existing records explicitly.
  A new source never opts itself into memory, alerts or paid processing.
- **Revocation.** Recheck access on capture, processing, each read, export
  and send. Block affected evidence, derivatives and queued messages immediately.
  Remove restricted content per policy. Rebuild from remaining evidence, retain
  permitted audit history and reapply revocations before serving a restore.

### Headline handling

**V2 today.** The [GDELT collector](../src/news_agent/v2/headlines.py) matches
names, aliases and marked tickers locally about every 15 minutes. It checks feed
windows and stores distinct matching HTTPS links from each accepted poll with titles,
possible tickers, roster fingerprint and observation and feed times. Feed time
cannot establish publication. Unchanged repeats are skipped. Changed matches
create revisions. Reading priority stays separate from evidence and alerts.

**Owner reads.** [The pool reader](../src/news_agent/bot/pool_evidence.py) checks
the enabled collector, current scope and latest revision on every request.
It takes the latest link per saved story per UTC hour before applying the
40-story hourly limit. Exact observation lookups bypass that sample.
[Company attribution](../src/news_agent/v2/pool.py) then
checks each stored ticker hint against the displayed headline. It drops
incidental platform, product and supplier mentions, keeps separately involved
companies and rechecks the requested ticker. This can only narrow the set
of hints. Stored observations and the collection scope stay intact.

Collection and attribution recognize registered names next to Han characters.
[Additional business cues](../src/news_agent/ingestion/business_cues.py)
cover selected international reports of incidents, regulation, financing,
contracts and other business changes. A cue can surface an unverified lead.
It confers no rights, issuer vote or alert priority.

For syndication, require the same complete headline after stripping a known
publisher credit, compatible company and revision context, matching body
when present and a direct match within 36 hours. Keep unknown publisher labels
separate. All original observation IDs remain available for permitted follow-ups.

Local screening keeps business cues, suppresses obvious consumer and investment commentary, and
orders leads with B's event comparator. A figure or correction earns priority
2, other business cues 1. Tentative language subtracts 1. More recent
observations win ties before stable IDs. Prefer different ticker hints and
remove repeated URLs and normalized titles. These temporary priorities never
populate the verified event, theme or issuer tables. A ticker hint can be wrong.
See [Telegram limits and exact replies](telegram-upgrade.md#five-minute-check).

**B2 option.** The same screen can sort by action, rough scale, source,
recency and repetition. A preceding 24-hour sample is used only to identify
repeats. An overlap between two recognized publishers adds at most one
priority point. It never verifies a claim or authorizes a theme. See the
[weights, blind results and limitations](../reports/eval/discovery-pool-b2-20261230.md).

**Headline evaluation.** A [private comparison](../src/news_agent/evaluation/discovery/pool.py)
can send the exact title from a reviewed
[GDELT Project](https://www.gdeltproject.org/) Article List extract. Require
current permissions for that feed and use, an exact scope and title digest
for that observation, and the same display guards as the bot. Otherwise
the model receives only bounded derived signals. Keep publisher links,
article bodies, database keys and saved conversations out of the packet.
This evaluation has no scheduled or Telegram model path.

**Article-opening priority.** After company attribution and deduplication,
the [review worker](../src/news_agent/v2/headline_review.py) sends every permitted
new GDELT lead through the same [Decisions question](../src/news_agent/v2/importance.py)
when enabled. A probability of at least 0.50 selects a link for reading. No
direct picks bypass the model. When the score is unavailable, the deterministic
screen supplies the reading priority. A valid low score always wins.

**Selective reading.** The [reader](v2-capture.md#selective-article-reading) checks
the publisher's own policy, fetches a selected page and stores bounded evidence
separately. [Extraction](../src/news_agent/discovery/reported_events.py) requires a
named participant and a directly stated action in the same sentence. With separate
permission, Decisions can prioritize cited events or check an explicit proposed
claim when the strict rules abstain. Official feeds use local rules only.
[Private event groups](../src/news_agent/v2/event_groups.py) preserve issuer
identity, publisher provenance and conflicting amounts across revisions.
The [paired evaluation](../reports/eval/reading-pipeline-20261231.md) found
low recall for indirect statements. Reading and model checks default to off.

**Target.** Screen both coverage groups locally. Include NYSE aliases and
product or industry terms so a lead can lack a ticker. Keep bare headlines
private. An unclear identity never creates a company link.

- Compare verified names with issuer archives. Flag missed disclosures for
  reconciliation. For discovery-only names, group repeated leads and suggest
  primary sources for review. Coverage changes only in a reviewed roster version.
- For a novel, potentially material story, fetch the full article only from an
  approved publisher with permission for the intended uses. Apply the normal
  host, content and date checks. If the body is unavailable, keep only the lead.
- An admitted article can support an attributed event before an issuer speaks.
  It can appear in permitted evidence search or challenge a thesis. It cannot
  establish primary coverage, qualify an issuer vote, prove a supplier link or
  turn the headline collector into an urgent alert source. Fold later issuer
  evidence into the same event when justified. Preserve when each became known.

Measure verified gaps found and useful new events per fetch against duplicates,
unmatched leads and cost. Keep the existing urgent alert intake independent.

### Coverage manifest

Use one dated production roster with verified and discovery-only statuses.
Record exclusions and missing commercial roles. Uncovered suppliers stay private.
Choose additional official sources by missing role, dated correction
archive, text quality and reliability, breaking ties by issuer ID. Record owner,
endpoint, rights, archive, observed cost, sample period, missing sections and
rejections. Expand in reviewed batches and report actual coverage. Theme approval
requires at least three independent eligible issuers.

## 2. Collection reliability

| When | Scheduler responsibility |
| --- | --- |
| Each poll | Keep the nine feed schedules. Start new feeds at 15 minutes or slower per terms. Share host limits, stagger HTTPS requests and cap bytes and time. Allow only reviewed paths on public hosts. No arbitrary redirects. Fetch outside transactions. |
| Catch-up | Overlap for corrections. Read three recent items plus one page of up to 25 older items per tick initially. Keep both head and continuation. Retry with backoff. A loop, truncation, parse failure or missing page leaves a gap. |
| Commit | Lock the source and article key, recheck permissions and cursor generation, then write revisions, rejection reasons and cursor together. Never advance contiguous coverage over a gap. |
| Nightly | Compare publisher IDs, links and hashes with an independent archive for omissions, corrections, removals, duplicates and lag. Missing inventory means unverified completeness. |
| Each request | Resolve at the cutoff the issuers, expected sources, exclusions, intervals, last fetch, usable observation, contiguous success and audit outcome. Separate headline, verified, assessed and selected counts. A feed outage changes coverage only. A changed source mix requires a fresh baseline. |

## 3. Storage

These are logical records. The [storage migration](discovery-migration.md#storage-compatibility)
reuses compatible V2 identifiers and adds discovery revisions alongside V2
without rewriting old messages, runs or evidence.

| Entity | Record |
| --- | --- |
| Articles | Source and provider key, content revision, publisher, origin chain, publication and observation times, permitted text, passage offsets, headers and speaker. |
| Events | Stable event ID, revision, predecessor, known time, validity, type, product, period, direction, commercial milestone and typed attributes with units and comparison basis. |
| Themes | Stable business mechanism, aliases, revision, publication state, decision and policy version. |
| Companies | Stable issuer ID, dated tickers, industry, roster version and coverage status. |

| Link | What it records |
| --- | --- |
| `event_evidence` | Event revision and field → exact article revision and passage. Record support, correction, contradiction or reprint, origin and extraction version. |
| `event_companies` | Event → issuer and role. Multiple participants can share one event. |
| `theme_events` | Theme revision → supporting or opposing event revisions and the specific fields used. |
| `theme_companies` | Theme → issuer, role, direction, supporting event fields, disclosed or inferred link, validity interval, scale and what would break the link. |

Keep stable keys and common filters in columns. Use validated JSONB for
event-specific attributes. Index source keys, revision order, cutoff times
and reverse evidence links. Each material value must resolve by event ID,
revision and field to its own passage, including the location within a table.

Keep source permissions, coverage intervals, costs, delivery receipts and owner
actions as operational records. Record thesis changes against the affected
theme and company. Keep private answers, delivery, checkpoints, notes and
ratings outside MCP. No periodic report table is a prerequisite for reads.

**Consistent reads.** Assign a committed generation to each atomic change
of the eligible records, including their links, coverage and applicable policy.
Serialize publication of the generation in the same short transaction as the
change. Retain dated revisions, including closing records for superseded links.
Use the [read pin](discovery-mcp.md#one-time-boundary-per-request) to select
the last version available at the cutoff within that generation. Index by
entity, availability time and generation. Recheck current access and invalidation
even on historical reads. Compare periods from this history directly. Capture
[report references](discovery-interfaces.md#history-without-periodic-snapshots)
only when an answer is produced.

**Time.** Preserve UTC instants and original precision for the business period,
publication, first observation, amendment, extraction, proposal, approval,
report generation and receipt. Use only versions available at the requested
cutoff. Date-only records cannot establish urgency. Exclude unresolved time zones
from timing comparisons. Late imports, corrected timestamps and refetched text
become usable when observed. They cannot backdate a discovery, repair a missing
historical passage or trigger a new alert.

## 4. Extract and deduplicate events

Parse issuer, action, object, period and quantities from the source fields,
sentences and table rows. Keep headers, units, speaker, conditions and negation.
Split independent developments in one article. Group attributes of the same
development on one event. Missing values stay unknown. An unresolved identity
or unsupported claim cannot enter a published conclusion.

Use Python rules first. For complex language, test a structured LLM extractor
against the rules on the same permitted passages. Validate every returned field
against its cited span and reject invented names, values or links. Keep this
optional path off until it improves held-out accuracy within budget.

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

### Current extraction limits

The [offline parser](../src/news_agent/discovery/extraction.py) records
`local-v2` on new citations. It holds denials, plans and conditional orders
for review. A completed withdrawal of a conditional order still counts as a
withdrawal. A bound such as “up to $12m”, a range, a per-unit rate or
an unsupported currency leaves the exact amount unknown. The quoted sentence
remains available. With a confirmed reversal the writer suspends the earlier
claim even when no amount can be normalized.

The rules support unqualified USD and EUR amounts on the covered US feeds.
A bare dollar sign assumes USD. Review other currency contexts and unfamiliar
wording independently. Shares require a positive numerator no larger than the
comparable total. These are conservative checks on single statements. The
[regressions](../tests/unit/test_discovery_extraction.py) do not establish
real-news accuracy. Rerun dated packs from scratch when comparing versions.
Persisted revisions remain as recorded.

### Deduplication

**Today.** [V2 capture](../src/news_agent/v2/capture.py) groups by accession,
publisher release ID or normalized title and text. [Alert evidence](../src/news_agent/alerts/evidence.py)
also catches [some rewrites](../src/news_agent/ingestion/dedupe.py) from one
publisher about one issuer within 36 hours. Cross-publisher accounts of the
same deal can still appear as separate events.

The [capture and hourly news workers](v2-capture.md#discovery-and-search) share
hybrid retrieval. Intake groups likely copies for display while preserving
separate receipts. The hourly worker rechecks current sources before counting hosts.
The enrolled issuer
adapter records the separate Dedup D matcher’s outcomes, fallbacks and truncated
searches in shadow mode. It keeps the existing commitment identity and correction
rules. A news lead cannot be copied into the approved issuer ledger.

**P0 · Dedup D.** Combine full-text and vector search to find possible matches.
Structured rules decide whether to link the evidence, revise an event or keep
events separate. No model votes on duplicate pairs. Keep every permitted citation.
Count reporting origins and business commitments separately.
Ten outlets repeating a wire story give one origin.
Two independent accounts of one contract still give one commitment.

| Question | Match rule | Result |
| --- | --- | --- |
| Have we seen this article? | Use a source-scoped provider ID or canonical URL. Compare content and correction or withdrawal metadata. | Skip unchanged retries. Append a revision for changed text or status. A timestamp edit alone earns no new credit. |
| Is this a reprint? | Check original release or wire attribution and normalized full text. Use conservative rewrite matches to locate copies. | Keep permitted citations, count the upstream origin once. Never decide from a title or truncated prefix alone. |
| Is this the same deal? | Prefer a scoped order or project ID. Without one, require compatible parties, product, period and explicit evidence of the same commitment. | Link buyer and seller reports to one event. Keep different orders in the same issuer’s ID system separate, even on the same day. |
| Did the deal change? | Check the exact project, period, action, parties, quantity, units, amendment language and negation. | Append a revision for a correction, delay, shipment or cancellation of that commitment. Preserve the prior view. Never count milestones as new independent orders. |
| Is the theme already known? | Compare the underlying product, constraint, change and linked events against existing themes and aliases, including suspended ones. | Update the matching theme. A rename cannot earn another first notice or bypass a suspension. |

**How a match works**

1. Check source identifiers, hashes and explicit corrections first. Look up
   scoped order IDs across history even if the text is entirely different.
   A release ID identifies a document that may contain multiple orders.
2. For unresolved items, retrieve candidate articles and events with PostgreSQL
   full-text search and pgvector cosine similarity over permitted passages.
   Fuse both lists using [reciprocal rank fusion](#shared-search). Preserve
   direct identifier matches regardless of rank. Compare each proposed event
   against the original commitment, never through a chain of weak matches.
3. Apply the table above. A high similarity score cannot override conflicting
   IDs, parties or periods. If linkage is unclear, keep both accounts, withhold
   extra confirmation credit and record why. For a known order with conflicting
   amounts, flag that field until resolved. Never suppress a correction or
   cancellation because its wording resembles the original.

Serialize writes on the stable source or event key. Recheck the latest version
after acquiring the lock. Record the reason and source references for each merge
or split so it can be reversed. Recompute affected links after a repair. Deduplicate
model work by material inputs and policy version. A mirror never triggers
another proposal, vote or notification.

**Future improvement · Dedup E.** Only if the [P0 benchmark](discovery-verification.md#p0-deduplication-benchmark)
shows recurring ambiguous cases, test an OpenAI Decisions second opinion on those
pairs in shadow. It has no merge authority, production calls or allocated spend
in P0. Keep theme approval independent of duplicate matching.

### Corrections

**An order can be withdrawn in a later quarter.** A matching scoped order ID
with a different period on a reversal produces `period_conflict` for review
in the [pair matcher](../src/news_agent/discovery/dedup.py). It earns no match
credit. An unrelated order and a new quarter's positive order remain separate.

The [isolated writer](../src/news_agent/discovery/writer.py) also has the
source revision history. It accepts a changed-period correction, withdrawal,
delay or cancellation of the same issuer commitment and product when the
source policy, origin, release key and URL agree. Both records require
precise times, a later observation and a nondecreasing publication time.
The new dated revision suspends the affected approval and cancels the preview.
If just the key or URL differs, leave the link unresolved, suspend the
affected approval for review and leave the poll incomplete. Other unverified
changes remain unresolved. Imports cannot reverse a current claim.

A pending vote must recheck source coverage. An incomplete interval recorded
since the first original revision on each contributing feed blocks approval
until later successful collection on that feed covers the gap in full.
Rewording a claim on the same or another feed cannot reset that clock.
Only repairs known at the requested cutoff count.
An unrelated successful poll cannot clear the gap. A suspended approval
still requires explicit restoration. See the [cross-period controls](../tests/regression/test_discovery_reversal_period_postgres.py).

Replace only affected fields in a new revision. If a passage is withdrawn,
recheck its dependants immediately. Withhold disputed or unsupported fields
and withdraw the event only if the underlying claim no longer stands. A delay
or cancellation changes the commercial outcome while the event stays active.

Recheck dependent themes, company links, current briefs and queued sends before
serving them. A withdrawal of approval evidence triggers suspension even if
other evidence remains. Keep historical citations when permitted and show
the current correction separately. Corrections never wait for a model or a batch.

## 5. Models and search

| Task | Responsible component | Boundary |
| --- | --- | --- |
| Reading priority | One Decisions predicate per permitted deduplicated GDELT lead, local fallback | Worth opening? This never verifies an event. |
| Materiality | Local filters, optional Decisions assessment of admitted evidence | Could this change the business outlook? A high score alone authorizes no message. |
| Urgency | Existing V2 alert rules and Decisions client | Should this interrupt the owner now? Preserve its trusted sources, budget and delivery checks. |
| Theme proposal | Generative LLM over grouped, cited events | Suggest a shared change, a name and event references, or return no proposal. |
| Theme approval | Separate OpenAI Decisions classification after local checks | Approve, hold or reject. The scheduler validates and applies the result. |
| Ranking B | Read-only MCP | Rank eligible evidence deterministically. Return reasons and limitations without paid calls. |
| Ranking C | Main agent running a report skill | Select and explain cases inside B’s shortlist. The host checks the result and owns fallback and delivery. |

Reuse the [provider transport](../src/news_agent/alerts/openai_decision.py)
and [budget reservations](../src/news_agent/v2/scoring.py). Keep the alert
contract intact. Pin the tested model and contract per task. The proposed
classifier uses `gpt-6-luna` with `POST /v1/decisions`. The generative call
has a separate structured output contract. Neither model can execute actions.

Reserve a maximum charge before each call. Bind each attempt to its purpose,
material input digest, permissions, model and policy. Record usage, actual cost,
time and verdict. Reconcile unknown timeouts before retrying. Discard stale
answers while recording incurred charges. Never include private owner data.
Treat quoted material as untrusted.

### Shared search

- **P0 ingestion.** Filter by permissions, time, source and applicable issuer
  or period constraints before ranking. Reuse [V2 fusion](../src/news_agent/v2/discovery.py).
  Take up to 100 hits per channel, sum `1 / (60 + rank)` per passage and
  compare a bounded shortlist of distinct candidates. Tune shortlist size on
  development cases. Fusion orders candidates and never authorizes a merge.
- **Vectors.** After exact checks, reuse permitted embeddings by content,
  extraction version and model. Generate missing vectors asynchronously under
  the shared budget. Exclude unavailable, revoked, incompatible or post-cutoff
  vectors. Fall back to exact and full-text checks and record the reason.
  Recheck unresolved matches when vectors arrive without backdating results.
  Collection, corrections and urgent alerts never wait for embeddings.
- **Reader.** P0 evidence queries use exact IDs, product codes, aliases and
  full-text search. P1 tests hybrid passage ranking for investors separately,
  using compatible stored vectors. MCP never calls a model. Preserve exact
  citation lookup, speaker, units, conditions and negation. Rank by directness,
  period fit and independent support. Collapse reprints and search separately
  for contradictions. Omit ratios when the denominator cannot be shown.

### Spending and calibration

| Ledger | Hard ceiling | When enabled |
| --- | --- | --- |
| Isolated evaluation | **$10 cumulative** across all experiments, generation, Decisions, embeddings, answering, judges and retries | Explicit evaluation authorization. Subtract any already consumed allocation. A new batch, month or failed run does not reset the limit. |
| Production discovery | **$5 per UTC month combined** for proposals, optional extraction, Decisions, embeddings and ranking C | Zero until release approval. Existing alert and legacy research ledgers stay isolated. |
| Reader | **$0** provider spend | Every MCP call and its local fallback. |

Reserve against the parent ledger for all workers, including concurrent processes.
Derive the upper bound from maximum billable inputs, questions, cache writes and
applicable rate multipliers. Count cached tokens only once. If price, remaining
allowance or an outstanding payment is uncertain, hold. Track invoices separately
from estimates and carry unresolved liabilities across rollover without releasing
the original reservation. At 80% switch reports to B and stop optional extraction, assessment,
embedding and P1 work. Prioritize required votes on qualified candidates. Include input
and output tokens for generation. Refresh the applicable prices before launch.
Adding generation to the shared ceiling requires release approval.

The [provider boundary](../src/news_agent/discovery/provider.py) now supports
an explicitly supplied transport and reviewed, expiring tariff. It has no
default credentials or scheduler activation. The caller binds the worker to
an exact database and an approved remaining allowance. Record any spending
outside this ledger before setting that allowance. The database stores
`provider:evaluation:all` separately from each `provider:production:YYYY-MM`
and from the existing `fixture:*` rehearsals.

`call_provider` takes an authorization function that reads the current
evidence, source rights and owner state and returns their digest. It commits
one reservation before transport, accounts for usage even when the answer
is invalid and rereads authorization after transport. Publication must recheck
the same state under its own lock. A duplicate request never calls again.
Idempotency includes the complete pinned request and authorization digest;
the scheduler must reuse that request and cutoff while material evidence is
unchanged, rather than adding each poll's timestamp to a new paid request.
Any unfinished, unknown or over-limit charge holds other requests, including
after a month changes. Verified reconciliation can settle an unknown cost.
Transport must make one attempt with no implicit retries. Refusals, invalid
answers and stale evidence still consume their recorded usage.

The runtime uses the existing tables and bounds. It does not turn the
fixture proposal runner or recorded-vote publisher into a live path. Live
transport compatibility, tariff validation and launch remain separate gates.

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

1. **Group.** Twice daily, group new or materially changed events with related
   activity over the previous 30 days. Use products, actions, constraints and
   commercial milestones. Search for contrary evidence too. Include unfamiliar
   terms and require no user-supplied ticker, sector or theme. Reconcile missed
   groups weekly. Skip unchanged input sets across both schedules.
2. **Propose.** Give the generative model bounded, permitted excerpts and event
   references. Require a name, shared business change, supporting and opposing
   references, or no result. Reject references outside the input and unsupported
   assertions. An industry label, common sentiment or similar phrasing is
   insufficient. Resolve aliases before creating a private candidate. Keep
   manual seeds separate. If generation is unavailable, retain changed groups
   for a later run. Existing corrections and reads continue.
3. **Check.** Match at least three distinct issuers to three independent
   commercial events in 30 days. Each needs its own dated primary disclosure.
   Collapse shared orders, parent companies, repeated milestones and syndicated
   sources first. Each event must support the same business change. Include
   contractions. Hold ambiguous overlap or unresolved material contradictions.
4. **Decide.** Send one bounded packet per qualifying material change with
   permitted support, opposition, gaps, competing theme and cutoff. Decisions
   must approve the change, confirm a common mechanism and find no material
   contradiction. Validate all answers, model identity, probability ranges and
   usage. A refusal, failure, disagreement or low confidence keeps the candidate
   private. A rejection requires changed evidence before another vote.
5. **Publish.** Under a lock on the mechanism, recheck current evidence, votes,
   permissions, pause and vetoes. Commit approval and the first notice intent
   together, or record why delivery is off. Use a unique owner and mechanism
   key. After opt-in send one notice per new approval without a daily cap.
   A supported beneficiary is optional for approval.

**Only three theme states.** An unapproved idea stays a `candidate`. Passing
all checks makes it `approved`. An owner Revert or withdrawal of approval
evidence makes it `suspended` immediately. Cancel pending positives and lead
with the correction. Restoration requires current qualifying evidence, a valid
new vote and explicit owner Restore. Neither aliases, merges, new evidence,
restarts nor global resume can clear the lock. Restoration creates a new
revision and never repeats the first notice.

Reassess existing themes on material changes. Compute support, freshness and
momentum from eligible events at read time. Aging support or a source outage
suppresses new selections without implying a contraction. Negative evidence
can weaken one company case while unrelated links remain valid. Deny revoked
passages and dependent claims immediately. Restored permissions alone cannot
unlock a suspension.

### Prepared automatic approval

The [approval function](../src/news_agent/discovery/automatic_approval.py) accepts
an enrolled product and builds a constrained mechanism from its cited actions.
The [private worker](discovery-engineering.md#private-decisions-worker) is disabled
by default. Its fixed transport has no delivery hook. Live activation is pending.

| Gate | Required behavior |
| --- | --- |
| Evidence | Verify the roster and rights for each primary disclosure, coverage, dates and exact citations. Require three independent issuers, commitments and origins within 30 days. Hold conflicts, untracked extra support and suspended themes. |
| Authority | Drain the V2 writer before switching to the private discovery writer. Pin its epoch and recheck evidence, permissions, pause and reversal state before spending and publication. |
| Cost | Use one no-retry Decisions call with reviewed, unexpired pricing and a durable reservation within the shared $5 UTC monthly ceiling. An unchanged packet uses the same request identity. Unknown charges block more work. |
| Vote | Calibrate the high-confidence thresholds before enabling the live caller. A missing, weak or stale vote cannot approve. A withdrawal or owner reversal requires explicit restoration. |
| Delivery | Approval writes a private revision. No notification is queued. Sending and owner controls have a [separate release plan](telegram-upgrade.md). |

The [recorded-response regression](../tests/regression/test_discovery_automatic_approval_postgres.py)
exercises the production budget and approval path in a disposable database.
Live accuracy and access require separate checks. Keep the transport
compatible with the [Decisions response](https://developers.openai.com/api/reference/resources/decisions/methods/create).

### Offline proposal and vote rehearsal

[One disposable pass](../src/news_agent/discovery/proposals.py) scans the
current 30-day primary evidence by exact product, without caller-supplied
product, sector, ticker or theme hints. Capture still supplies each product
field. The runner holds ambiguous groups, adverse disclosures and groups
without three independent developments before simulating spend. The
[request contracts](../src/news_agent/discovery/proposal_contracts.py) accept
a structured proposal or abstention and a separate Decisions classification.
Names are constrained to the product and the extracted commercial milestone.
Words such as “pre-production” cannot establish production activity.
The independent verifier checks all citations and stances again. The current
writer tracks all three to twenty mutually independent witnesses for withdrawal.
Groups with overlapping or excess citations are held as `untracked_support`
before either request. The vote records the lowest reported confidence across
verdict, shared mechanism and contradiction. All three must reach 0.90 in
addition to the [probability thresholds](#spending-and-calibration).

Replay **forward only**. Load events through the cutoff, run the pass, then
load later revisions. The current-rights reader excludes superseded facts.
Preloading a day-11 withdrawal before running day 10 can therefore produce
`incomplete_census` and suppress the earlier approval. Use a fresh disposable
database for each replay that moves the cutoff backwards.

The pass defaults off. Tests supply a virtual clock, recorded responses
and a simulated evaluation allowance on local `news_agent_alert_tests`.
Each stage reserves once per material input and rights version. A changed
revision, permission or pause epoch discards an in-flight result while
retaining its charge. Unrepresentable charges or impossible output counts
leave an unknown liability that blocks distinct requests until reconciliation.
There is no transport, scheduler, live key, new migration or delivery.
Reproduce the [regression cases](../tests/regression/test_discovery_proposals_postgres.py)
on a migrated [disposable database](../tests/README.md) with
`PYTHONPATH=src .venv/bin/pytest tests/unit/test_discovery_proposal_contracts.py tests/regression/test_discovery_proposals_postgres.py`.

This rehearsal measures control flow. Live wire compatibility, pricing,
model precision and recall, cross-product grouping and recovery of interrupted
attempts still require separate validation. Run the
[approval benchmark](discovery-verification.md#approval-quality) before launch.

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

Join participants and theme exposure through the four links in
[storage](#3-storage). Read industry from the dated company record. A theme
can span several industries. Store direct, indirect or bottleneck exposure
with positive, negative or mixed direction. Trace up to three steps from
demand through a product or constraint to a seller, supplier or infrastructure
provider. Check each step against cited event fields, reject cycles and
disclose truncation. No separate graph service is required.

Require the beneficiary’s own exposure disclosure. Only named counterparties
support a contract claim. Leave size and customer unknown otherwise. Return
the strongest supported indirect path, rejected alternative and reason.
An approved theme can have no qualifying companies.

Each case binds theme, issuer and stable claim. Append the original rationale,
support and opposition, assumption, invalidation condition, next test, first
observation, proposal, approval, appearance and subsequent transitions. Each
transition records prior claim, new fact, cited revision and verdict of stronger,
weaker, mixed, unchanged or unknown. Close disproved cases with a reason. Recovery
requires new evidence and honors locks. A dismissed case needs a genuinely new
milestone. A missing interval cannot establish unchanged status.

### Selection and attention

Use the [ranking contract](discovery-mcp.md#deterministic-ranking-contract)
for industry breadth, theme momentum, company priority and event materiality.
Industry and theme views explain the evidence. They cannot allocate daily
slots or hide a high-priority case outside the leading industry.

A daily case needs a material change, approved theme, supported company,
counterargument and an open financial question. Rank comparable disclosed
impact first, then disclosed commitment, then unknown scale. Break ties by
independent developments, explicit exposure, recency, issuer ID and claim ID.
Keep incompatible dollar amounts separate. Preserve known opposition.

[The report skill](discovery-interfaces.md#ranking-and-report-generation)
applies private repeat suppression across themes, prior reports and alerts.
Show corrections before the zero to two daily ideas. Return up to five themes
for weekly requests. C may reorder the eligible shortlist with cited reasons.
B remains reproducible without C. Evaluate the [P1 decision dimensions](discovery-p1.md#3-decision-support)
as explanations on a fixed selection.

Follow the [peer protocol](discovery-p1.md#2-attention-gaps). Freeze the same
dated measured cohort for a combined label and consolidate share classes.
Improving business evidence and both attention measures below median are
required for “potentially overlooked”. Thin or incomparable inputs stay unknown.
No paid data assumed.
