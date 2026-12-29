# Investment discovery · engineering plan

**Scope** — [PR #50](https://github.com/whr129/Hello-Stock/pull/50) at `3e484b7`,
all five product documents and the owner decisions recorded below. Baseline
application `bac3aee`, schema `0013_source_poll_health`. The [current offline implementation](../reports/eval/discovery-verification-20261228.md)
includes the restricted reader, five report skills, dated archive replay,
recorded proposals and votes, diagnostic matching and the trial scorecard.
See [reproduction steps](../tests/evaluation/discovery/README.md). V2 remains the only polling loop. The
[issuer adapter](#issuer-capture-runtime) and [private reader](v2-mcp.md)
require explicit configuration. Trials, paid calls and new deliveries remain disabled.

**Recommendation** — Add one discovery workflow inside the current Python application.
The scheduler derives and publishes discovery records and owns scheduled sends.
The bot records authenticated owner actions and interactive replies. Both use
PostgreSQL. Start with the evidence that would let us prove an idea wrong.
A useful release must discover
a change without a ticker, connect it to an independently supported beneficiary,
and withdraw the affected conclusion without losing the prior case.

| Read in order | Decision it settles |
| --- | --- |
| 1. [Requirements and current gaps](discovery-gap-review.md) | What is already built, what will break if reused unmodified, and all P0/P1 obligations |
| 2. [Data and decision design](discovery-data-design.md) | Collection, evidence schema, condensation, Decisions, retrieval, autonomy, relationships and ranking |
| 3. [Reader, agent and delivery](discovery-interfaces.md) | [Seven reads](discovery-mcp.md), five report skills, ranking, authorization and Telegram |
| 4. [Upgrade and migration](discovery-migration.md) | What to deploy in each release, backfill, shadow traffic, rollback, monitoring and stop conditions |
| 5. [Evaluation framework](discovery-evaluation.md) | Baselines, benchmark design, offline scorer and success criteria |
| 6. [Testing and release evidence](discovery-verification.md) | Walkthrough, blind benchmark, cost controls, operating targets and release decisions |
| 7. [Continuous evaluation](discovery-monitoring.md) | Theme regressions, market outcomes and weekly and monthly Telegram summaries |

The product contract is [the roadmap](opportunity-discovery.md), [P0](discovery-p0.md),
[P1](discovery-p1.md), [Codex tasks](discovery-mcp.md) and [evaluation](discovery-pilot.md).
These product requirements have been revised together. The original proposal remains
available at the [pinned PR revision](https://github.com/whr129/Hello-Stock/tree/3e484b734e95b15e8ffeff5571506e2d4b0fbad5/docs).

**Release path** — A proves one lifecycle offline. B tests private optical
discovery over 20 trading sessions. C earns broader coverage through fresh
industry and no-hint trials. D retains only P1 improvements that beat their
controls. E requires independent review and explicit owner opt-in. Approval
of a theme never authorizes a new source, payment or delivery channel.

## Company coverage

Maintain one roster with [two mutually exclusive statuses](opportunity-discovery.md#two-production-groups).
Start from the 100 screened names. The nine direct-feed owners are candidates
for verified coverage. The remaining 91 start in discovery only. Reconcile source
permissions before cutover. The six original benchmark names remain ordinary
verified companies if they pass the same checks. Test membership confers no
extra collection, ranking priority or alert eligibility.

## Target architecture

**Write evidence continuously. Build reports on request.** One PostgreSQL
database stores dated articles, events, themes and companies. Both scheduled
and interactive requests use the same [skills](discovery-interfaces.md#skill-catalog)
and [seven reads](discovery-mcp.md#p0-research-tasks). No discovery query
depends on a scheduled job having published a research snapshot.

```mermaid
flowchart TD
    Sources[Issuer feeds and permitted reporting] --> Articles[Article revisions]
    Headlines[Headline screen] -->|Selected and permitted| Articles
    Headlines -->|Metadata only| Leads[Private leads]
    Articles --> Dedup[Exact checks, hybrid retrieval and matching rules]
    Dedup --> Events[Versioned events with cited fields]
    Events --> Propose[LLM groups related business changes]
    Propose --> Gate{Three independent issuers and Decisions approval?}
    Gate -->|Hold| Private[Private candidate]
    Gate -->|Pass| Themes[Approved themes and supported company links]
    Events --> DB[(PostgreSQL history)]
    Themes --> DB
    Request[Telegram request or scheduled trigger] --> Skill[Host runs one report skill]
    Skill --> MCP[Seven read-only MCP tools]
    DB --> MCP
    Codex[Codex after access review] --> MCP
    MCP --> Access{Authorized and valid evidence?}
    Access -->|No| Stop[Withhold affected claims]
    Access -->|Yes| B[B ranks eligible cases and supplies evidence]
    B -->|Enabled and funded| C[C selects and explains]
    C --> Check{Selection and citations valid?}
    Check -->|Yes| Report[Report and private references]
    Check -->|No| Template[B template]
    B -->|Default or model unavailable| Template
    Template --> Report
    Report --> Delivery[Requested reply or opted-in delivery]
    Themes -->|First approval after opt-in| Delivery
    Articles -->|Existing alert policy| Alerts[Urgent alerts]
```

- **Discovery.** Facts live on events. [Dedup D](discovery-data-design.md#deduplication)
  uses full-text and vector search to find candidates. Rules decide identity.
  Hold ambiguous support apart. [Dedup E](discovery-verification.md#future-improvement-dedup-e)
  remains a future experiment. Withdrawals and owner reversals lock affected
  themes immediately. Restore requires revalidation and explicit owner action.
- **Reading.** Bind each request to one cutoff and committed data version.
  Recheck rights and withdrawals on every call and before delivery. Use
  [ranking B](discovery-mcp.md#deterministic-ranking-contract) for a deterministic
  shortlist. [Ranking C](discovery-interfaces.md#ranking-and-report-generation)
  adds bounded model selection and explanation. Direct lookups can skip ranking.
  Missing evidence remains a gap under either policy.
- **History.** Evidence availability, report generation and confirmed delivery
  are distinct times. Store actual answers and exact references privately.
  Compare dated records directly, including periods with no generated reports.
  A requested answer never advances the scheduled delivery baseline.

The letters in **ranking B/C**, **dedup D/E** and **release gates A–E** name
independent choices. R0–R8 below describe deployment order.

## Owner decisions and deviations from the draft

| Decision | Adopted rule | Cost or failure mode accepted |
| --- | --- | --- |
| Theme approval | Two independent issuers remain a private candidate. Require three independent developments from three separate issuers’ own disclosures in 30 days and a high-confidence Decisions vote. No per-theme human approval. | Fewer, later discoveries. Thin supply chains may never qualify. No single order generates three votes. |
| Model role | A generative LLM proposes themes in P0. Local checks precede a separate required Decisions vote. Report selection is a separate task. | Outage or budget exhaustion blocks new approvals. Existing reads, withdrawals and factual ordering continue. |
| Report ranking | Ship deterministic B first. Enable C only after a paired comparison on B’s shortlist. Fall back to B on model failure. | A shortlist miss affects both. Measure retrieval before attributing gains to C. |
| Volume | Approve all qualifying distinct themes. After opt-in send one private Telegram ping per first approval, with no daily research cap. No low-confidence pings. | Twenty qualified themes can mean twenty pings. Measure interruptions and reversals. Preserve two new daily ideas and five weekly themes. Urgent alert limits stay separate. |
| Owner control | Revert one or pause all. A supporting withdrawal or owner reversal requires explicit restoration after evidence and model revalidation. | No silent recovery. An already read notification cannot be recalled. |
| Cost | Free authorized data. Shared $10 isolated evaluation ceiling. After release approval all new discovery generation including C, Decisions and embeddings share $5 per UTC month. | Optional extraction and article assessment compete for the same budget. No transcript subscription. |
| Coverage | Use one roster under 150 names with verified and discovery-only statuses. Sample 12–20 optical issuers for the trial. | No separate live test tier. The earlier 200–500 goal remains conditional. A small trial can yield zero discoveries. |
| Walkthrough | Retain the original two-company example as a hold. Add an independent third disclosure in a separate branch for the successful case. | The original May 9 selection would now be a policy violation. Both paths must be tested. |

**Unchanged boundaries.** The owner controls source rights, roster, budgets,
network access, launch, pause and restoration. Engineering owns validation, rollout
and recovery. The investor judges usefulness. Codex Finance handles valuation,
competition and deep investigation. Trading, portfolio management, multi-user
access, general dashboards, universal stock scores, retired brief/quote commands
and self-tuning remain out of scope. Existing chat, web, evidence replies, reports,
alerts, source administration, diagnostics and memory remain supported.

## Build sequence and dependencies

Use the [migration checklist](discovery-migration.md#release-checklist) for
promotion, rollback and live compatibility. Each step depends on the previous
one unless an independent comparison is specified. Freeze fixtures before
coding. Ship schema, disabled writer and reader in small changes.

| Release | Build in order | Required proof |
| --- | --- | --- |
| R0 · Baseline | Freeze V2 tools, commands, reports, alerts, replay results and clocks. Record consumer dependencies. | Legacy output unchanged, isolated fixtures work without network or paid calls. |
| R1 · Coverage | One dated roster, permissions, source intervals and gap audit. | Both exchanges, two disjoint statuses, no production test tier. |
| R2 · Capture | Reuse admitted observations. Store article revisions, passages, cited event fields, changes and source checkpoints. | Recover missed releases, late imports and corrections across restart. |
| R3 · Derive | Hand off theme writes. Add hybrid dedup D, versioned indexes, cost reservations, recorded proposals and votes. Link approved themes to events, industries and companies. | One writer. Ten copies count once. Separate orders survive. Two issuers hold, three can pass. A withdrawal locks the affected claim. |
| R4 · Read and report | Harden access and pinning. Add seven reads, B and deterministic rendering. Package the five skills and exercise both triggers in the built image. | [Gate A](discovery-verification.md#walkthrough-a) including an empty projection archive, exact replies, dated comparisons and denial tests. |
| R5 · Private discovery | Benchmark D before grouping. Calibrate generation and Decisions. Compare ranking C against B on identical inputs. Freeze the winning eligible policy before the optical trial. | [Gate B](discovery-pilot.md#prospective-discovery-trial) over 20 trading sessions. Keep B when the comparison is inconclusive. No sends. |
| R6 · Expand | Repeat unguided discovery on grid equipment, energy infrastructure and one unseen field. Separately compare P1 retrieval, attention, decision explanations and checkpoints. | Gate C earns broader P0 coverage. Gate D retains only independently demonstrated P1 improvements. Protect untouched comparison periods. |
| R7 · Deliver | Include [weekly and monthly evaluation](discovery-monitoring.md) in opted-in weekly reports. Switch interactive and scheduled entry points. Verify opt-in, notices, receipts, correction priority, feedback and pause controls. | Gate E requires private previews, independent miss review and explicit opt-in per channel. |
| R8 · Retire | Verify the scoring split rehearsed in R5, stop legacy projection writes and archive the old read path. | No stale current reads, lost historical replies, duplicate sends or changes to urgent alerts. |

Start with one offline path from a disclosure to a cited answer. Test
deduplication before counting support. Automate discovery only once the reader
can explain its decisions. Rehearse recovery and authorization throughout.

## Design choices under pressure

| Question | Decision and tradeoff | Revisit when |
| --- | --- | --- |
| Rewrite or extend? | Keep one Python deployment and scheduler, with new domain logic under `src/news_agent/discovery/`. Use adapters for existing V2 observations and reads. This keeps operations simple but shares CPU. | Measured ingestion or search load breaches the existing alert latency or memory budget after throttling. |
| Separate vector or graph database? | PostgreSQL with pgvector, four indexed links and bounded joins. One transaction can bind a revision, permission and correction. Extra indexes increase write cost. | Profiled plans at the expansion size miss read targets despite query and index changes. |
| Dynamic reads or periodic snapshots? | Compute from indexed versions at a fixed cutoff. This removes scheduling lag and adds query cost. Retain exact delivered references for follow-ups. | If measured reads exceed latency goals, profile joins and indexes before considering a disposable cache. |
| Extract every document with an LLM? | Parse event fields locally first. Test structured extraction only for complex passages. Spend generation tokens on changed event groups. This can miss unusual wording. | Independent archive audits isolate systematic extraction misses and a bounded challenger improves unseen recovery. |
| One agent or many? | One main agent with restricted tools and explicit owner commands. Keep external analysis separately attributed. | Add orchestration only if measured failures cannot be corrected by tool design or routing. |
| Optimize velocity or precision? | Accept sparse output and count abstentions. Preserve the thresholds even when the trial is quiet. | A complete comparison diagnoses missed independent mechanisms. A policy change requires a fresh holdout. |

## Implementation ownership

| Boundary | Proposed change | Keep stable |
| --- | --- | --- |
| Ingestion and storage | Reuse source parsing, cooldowns and reviewed host rules. Own new data contracts, policies and SQLAlchemy models under `src/news_agent/discovery/`. Register them with Alembic. | Legacy article, observation, delivery and projection identifiers. |
| Scheduler | Register bounded discovery jobs in [jobs.py](../src/news_agent/scheduler/jobs.py). [Hand off the V2 theme worker](discovery-migration.md#switch-theme-writers). Use a single database lease per job and scope, a generation number to reject stale completions and a committed cursor for restart. | Existing polling cadence and alert workers. One active sender per channel. |
| Research | Keep event matching, citations, independence checks and publication deterministic. Isolate optional extraction, generation and Decisions behind separate validated contracts. | The V2 materiality and alert payloads, budgets and ranking formulas. |
| Readers | Add discovery handlers beside [V2 reads](../src/news_agent/v2/reads.py). Register the same typed arguments in MCP, CLI and the main-agent tool allowlist. | The five current schemas, exact evidence references and existing Telegram command meanings. |
| Reports | Package [the skills](discovery-interfaces.md#skill-catalog) with the application. Share one restricted runner between [scheduled](../src/news_agent/scheduler/reports.py) and interactive requests. | One delivery owner, no direct model sends, no change to unrelated chat or memory. |
| Owner actions | Keep private checkpoints, callbacks, rating and receipt handling in the bot and scheduler. Share only authorized evidence references and public cutoffs with the reader. | Private owner checks, unrelated memory and general chat. |
| Evaluation | Add discovery cases alongside [current evaluation fixtures](../tests/evaluation/) and the [offline comparison runner](../src/news_agent/evaluation/discovery/). | Existing replay inputs and the original ranking and historical labels. |

Keep existing 5–15 minute collection schedules and slower source limits. Extract
events after capture. Apply corrections and recheck existing themes immediately
on material changes. Urgent alerts never wait for discovery. Batch new theme
proposals twice daily and reconcile missed groups weekly. Reconcile source
archives nightly. For the trial, fix both batch times before launch and schedule
the second ahead of the 18:00 New York review cutoff. A late vote enters the
next eligible request after its approval time. Run provider calls outside locks
and recheck versions and permissions on commit.

## Next implementation increment

The [offline run](../reports/eval/discovery-cloud-run.md) records the frozen
V2 controls, coverage gaps, disabled prototype, verification commands and
remaining gates. Keep [R0](discovery-migration.md) as a regression check.
Resume at R2–R3 with independently audited archives and cross-source event
matching. Resolve ambiguous revisions, writer ownership and correction
recovery before bringing in a provider. The previous offline scorecard
deliberately includes bad observations. Keep those negative controls separate
from application results. No production change is authorized by a fixture.


## Issuer capture runtime

Migration `0019_discovery_capture` adds source bindings, observation receipts and
a read barrier. No feeds are enrolled at upgrade. There is no second HTTP loop.

1. Review [issuer identities and use rights](issuer-readiness.md). In a
   maintenance window, leave `DISCOVERY_CAPTURE_ROSTER` empty and set
   `DISCOVERY_MODE=capture`. Feed reviewed JSON to
   `python -m news_agent.discovery.runtime --enroll` over stdin. The
   [input contract](../src/news_agent/discovery/runtime.py) takes one literal
   product and one [dated roster](../src/news_agent/discovery/coverage.py).
   For each primary policy, `source` must equal the existing fixed feed URL.
   Verify the publisher, issuer, article path, quote limit and permission dates.
   Record the explicitly reviewed corporate parent, using the issuer itself
   only when that independence is established. Retain a real `rights_ref` for
   each permitted use. Public accessibility and fixture rights are insufficient.
   A missing feed, unverified issuer or mismatched identity aborts enrollment.
2. Enable `CHANGE_CAPTURE_ENABLED` and `ISSUER_FEEDS_ENABLED` and pin
   `DISCOVERY_CAPTURE_ROSTER` to the enrolled version. The scheduler reads
   up to 28 public arrivals per source every five minutes. It rechecks the
   active roster, source ownership and rights inside the writer transaction.
   Only arrivals observed since registration enter this queue. Historical
   imports remain separate. An exact, single order or contract identifier
   and a single supported product statement are required. Ambiguity costs recall.
3. Check `discovery_capture` counts and receipts. Each source commits evidence,
   statuses and checkpoints together. A busy writer yields until the next tick.
   Failed transactions retry on that cadence. A receipt set preserves arrivals
   that commit out of order. Unresolved rows require review, never automatic
   retry loops. Coverage stays incomplete until independently reconciled.
4. Pending corrections and disabled or reassigned feeds lose read visibility
   immediately. A rejected revision of admitted evidence revokes the whole
   source, including its other claims. Recheck the source and enroll a new
   version before resuming. A new roster cannot restore a suspended theme.
   To pause, clear the roster pin and restart the scheduler. Preserve receipts.

The first adapter covers only the nine fixed issuer feeds. The planned
12–20 issuer optical trial needs additional reviewed sources.

### Independent coverage

Use a separate publisher release archive or revision ledger. Never generate
the expected list from the collector under test. A poll or an archive without
correction history cannot certify an interval. The operator must independently
establish completeness, including a quiet interval, and retain the underlying
review. This release verifies supplied inventories. It does not crawl archives.

With the capture roster pinned, pass one reviewed [inventory](../src/news_agent/discovery/inventory.py)
per source to `python -m news_agent.discovery.inventory --reconcile` on stdin.

| Field | Required evidence |
| --- | --- |
| `roster`, `source` | Active version and exact primary feed URL |
| `archive_url`, `review_ref`, `independent_complete` | Separate HTTPS publisher path, durable non-secret review ID and explicit completeness confirmation |
| `start`, `end`, `reviewed_at` | Aware timestamps, at most 31 days. Include arrivals observed from start up to the exclusive end. Review after the end, never before enrollment. |
| `editions` | Up to 500 records. Each carries the canonical release URL as `provider_key`, revision number and `writer.fingerprint(body, commitment, product, origin)` computed from the independently reviewed edition. |

A mismatch records a gap and exits 2. Missing, changed, unexpected, pending
or unresolved editions block the interval. Reconcile all affected revisions
before retrying. A later failure supersedes earlier success. Certification is
known only at commit time and cannot change previous read pins. Start with
the registration boundary, then maintain continuous coverage. Include late
arrivals and every reopened interval. An incomplete first calendar day will
stay incomplete. The first eligible daily window starts at the next local midnight.

### Private Decisions worker

Leave `DISCOVERY_APPROVAL_LAUNCH_JSON` **empty** until separate cost authorization,
provider validation, calibration, model-use rights and the
[writer cutover](discovery-migration.md#r3-database-writer-fence) are complete.
Only the scheduler in private mode with the exact roster and epoch can opt in.
Its [launch contract](../src/news_agent/discovery/automatic_approval.py) requires
`approved`, `database`, `roster`, `monthly_usd` (at most 5), and reviewed
`pricing` with model, policy ID, review and expiry dates, input, output and
cache-write prices per million tokens. Keep credentials outside this JSON.

Every five minutes the worker considers the enrolled product. It rechecks
coverage, disjoint support, model permissions, owner state and writer epoch
before reservation and publication. The fixed Decisions transport never
follows redirects or retries. Unknown charges block further work. A successful
decision writes a private theme revision without sending a message. Clear
the launch setting and drain the worker before pausing or changing enrollment.
