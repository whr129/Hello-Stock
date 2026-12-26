# Investment discovery · engineering plan

**Scope** — [PR #50](https://github.com/whr129/Hello-Stock/pull/50) at `3e484b7`,
all five product documents and the owner decisions recorded below. Baseline
application `bac3aee`, schema `0013_source_poll_health`. This is a build plan.
No new feature, trial, access, spend or delivery has been enabled.

**Recommendation** — Add one discovery workflow inside the current Python application.
Keep the scheduler as the writer and PostgreSQL as the source of truth. Start with
the evidence that would let us prove an idea wrong. A useful release must discover
a change without a ticker, connect it to an independently supported beneficiary,
and withdraw the affected conclusion without losing the prior case.

| Read in order | Decision it settles |
| --- | --- |
| 1. [Requirements and current gaps](discovery-gap-review.md) | What is already built, what will break if reused unmodified, and all P0/P1 obligations |
| 2. [Data and decision design](discovery-data-design.md) | Collection, evidence schema, condensation, Decisions, retrieval, autonomy, relationships and ranking |
| 3. [Reader, agent and delivery](discovery-interfaces.md) | Seven tasks, tool contracts, authorization, owner actions, Telegram and failure handling |
| 4. [Upgrade and migration](discovery-migration.md) | What to deploy in each release, backfill, shadow traffic, rollback, monitoring and stop conditions |
| 5. [Testing and release evidence](discovery-verification.md) | Walkthrough, blind benchmark, cost controls, operating targets and release decisions |

The product contract is [the roadmap](opportunity-discovery.md), [P0](discovery-p0.md),
[P1](discovery-p1.md), [Codex tasks](discovery-mcp.md) and [evaluation](discovery-pilot.md).
The five documents have been revised together. The original proposal remains
available at the [pinned PR revision](https://github.com/whr129/Hello-Stock/tree/3e484b734e95b15e8ffeff5571506e2d4b0fbad5/docs).

**Release path** — A proves one lifecycle offline. B tests private optical
discovery over 20 trading sessions. C earns broader coverage through fresh
industry and no-hint trials. D retains only P1 improvements that beat their
controls. E requires independent review and explicit owner opt-in. Approval
of a theme never authorizes a new source, payment or delivery channel.

## Target architecture

```mermaid
flowchart TD
    Sources[Reviewed sources and dated identities] --> Gate{Allowed use and ownership}
    Gate -->|Lead only| Leads[Private source review]
    Gate -->|Evidence| Capture[Append revisions and reconcile archives]
    Capture --> Pass[Passages and normalized facts]
    Pass --> Event[Distinct business events and corrections]
    Pass --> Index[PostgreSQL full text and optional pgvector]
    Index --> Find[Discover commercial mechanisms]
    Event --> Find
    Find --> Test{Three independent issuers and events}
    Test -->|Insufficient| Hold[Private candidate]
    Test -->|Eligible| Vote[Budgeted Decisions vote]
    Vote -->|Low confidence or failure| Hold
    Vote -->|Pass| Approved[Versioned approved theme]
    Approved --> Case[Exposure paths and case history]
    Case --> Review[Completed reviews and changes]
    Event -->|Withdrawal| Lock[Suspend and require owner restore]
    Lock --> Review
    Review --> Read[Restricted read service]
    Index --> Read
    Read --> MCP[Read-only MCP]
    Read --> Export[Permitted offline export]
    Export --> Codex[Codex Finance]
    MCP --> Codex
    MCP --> Bot
    Approved --> Outbox[Private research outbox]
    Review --> Outbox
    Lock --> Outbox
    Outbox -->|Opted in| Bot[Telegram owner]
    Bot --> Controls[Revert, pause and restore]
    Controls --> Lock
    Controls --> Outbox
    Existing[Existing V2 collection] --> Urgent[Independent market alerts] --> Bot
    Existing --> Pilot[Six-issuer pilot and existing five reads]
    Pilot --> Read
    Review --> Trial[Isolated paired evaluation]
```

**Three clocks matter.** Ingestion records when evidence became available. A
completed review records what could be concluded at a cutoff. A receipt records
what the owner actually received. Searching current evidence must not alter a
completed answer. Withdrawing a current claim cannot wait for the next
scheduled brief. The [calibration policy](discovery-data-design.md#spending-and-calibration)
defines the proposed high-confidence thresholds and the evidence required to use them.

## Owner decisions and deviations from the draft

| Decision | Adopted rule | Cost or failure mode accepted |
| --- | --- | --- |
| Theme approval | Two independent issuers remain a private developing lead. Require three independent developments from three separate issuers’ own disclosures in 30 days and a high-confidence Decisions vote. No per-theme human approval. | Fewer, later discoveries. Thin supply chains may never qualify. No single order generates three votes. |
| Model role | Move the required theme vote into P0. Keep P1 judgments on priority optional and independently tested. | Outage or budget exhaustion blocks new approvals. Existing reads, withdrawals and factual ordering continue. |
| Volume | Approve all qualifying distinct themes. After opt-in send one private Telegram ping per first approval, with no daily research cap. No low-confidence pings. | Twenty qualified themes can mean twenty pings. Measure interruptions and reversals. Preserve two new daily ideas and five weekly themes. Urgent alert limits stay separate. |
| Owner control | Revert one or pause all. A supporting withdrawal or owner reversal requires explicit restoration after evidence and model revalidation. | No silent recovery. An already read notification cannot be recalled. |
| Cost | Free authorized data. Shared $10 isolated evaluation ceiling. New production Decisions plus embeddings share $5 per UTC month only after approval. | No new paid extraction or general transcript subscription. Missing peer inputs remain unknown. |
| Coverage | Start small. Engineering default is 12–20 optical issuers across Nasdaq and NYSE and fewer than 150 distinct live companies across lists until a separate expansion review. | The earlier 200–500 goal remains conditional. A small cohort can yield zero discoveries. |
| Walkthrough | Retain the original two-company example as a hold. Add an independent third disclosure in a separate branch for the successful case. | The original May 9 selection would now be a policy violation. Both paths must be tested. |

**Unchanged boundaries.** The owner controls source rights, roster, budgets,
network access, launch, pause and restoration. Engineering owns validation, rollout
and recovery. The investor judges usefulness. Codex Finance handles valuation,
competition and deep investigation. Trading, portfolio management, multi-user
access, general dashboards, universal stock scores, retired brief/quote commands
and self-tuning remain out of scope. Existing chat, web, evidence replies, reports,
alerts, source administration, diagnostics and memory remain supported.

## Build sequence and dependencies

Each row is a reviewable change or a small series of changes. Ship schema first,
then a disabled writer, then the reader. Freeze acceptance fixtures before coding.
A–E refer to the product releases, not individual deployments.

| Work | Needs | Implementation boundary | Evidence to finish |
| --- | --- | --- | --- |
| 00 · Baseline | Current main | Freeze legacy command, alert, replay, tool and schema fixtures. Add typed discovery inputs, clock controls and network-free replay. | Identical legacy behavior with discovery off. No background spend or sends. |
| 01 · Coverage | 00 | New cohort and source policy tables. Reuse roster evidence review without activating a V2 roster. Define exact source rights, issuer identity, exchanges and exclusions. | Versioned map across both exchanges. Show alias change, two share classes, disabled feed and denied use. |
| 02 · Capture | 01 | Add bounded archive and revision ingestion, interval audit, passage extraction and checkpoints. Feed from admitted V2 observations where possible. | Recover a missed fourth release and a correction after restart. No earlier knowledge from a late import. |
| 03 · Condense | 02 | Normalize typed claims. Separate copy, fact, order and correction identities. Build reverse dependencies before ranking. | Ten copies count once, two same-day orders survive, one withdrawn fact invalidates only its dependants. |
| 04 · Model and retrieval foundations | 03 | Build typed Decisions adapter, reservations, fixture votes, exact citation and lexical search. Add an isolated hybrid experiment after the lexical baseline. | Timeout, cap contention and quote checks pass. Lexical retrieval survives missing vectors. Live model use remains off. |
| 05 · Relationships and cases | 03, 04 | Build mechanism identity, links, exposure rules, thesis transitions, reinstatement locks, review comparisons and global selection. Use fixtures for the vote initially. | Reproduce the two-issuer hold, three-issuer approval and withdrawal. Reopen old evidence across two quarters. |
| 06 · P0 reader | 05 | Implement approved views, pinned review and pre-review search, four P0 tasks, CLI, export, fallback and agent routing. | Same authorized citations on each path. Deliver the isolated **A** packet. |
| 07 · Autonomous P0 | A | Replace fixture proposals with prompt-free scanning, deduplication, automatic Decisions approval, cost ledger, correction propagation and owner CLI. Use shadows first. | Meet independent approval and coverage gates. Run private **B** without sends. No seeded candidate earns discovery credit. |
| 08 · Generalization | B pass | Repeat with grid equipment, then energy infrastructure including LNG and nuclear fuel. Run a new cross-industry period with one unseen field. | Unguided **C** passes. Only now is all P0 demonstrated. Expand in reviewed batches. |
| 09 · Research improvements | Frozen B | Compare hybrid passage reranking, dated peers, seven decision dimensions, strongest challenge, private checkpoints and public diffs separately. | **D** is a per-feature decision on untouched cases. Hold C inputs fixed while developing P1. |
| 10 · Owner delivery | C pass, retained D features | Add private preview, approval pings, daily and weekly summaries, correction priority, controls, delivery ledger and feedback. | **E** needs safety review, preview evidence and explicit opt-in. Keep reads available with delivery off. |
| 11 · Operate | Each released slice | Run independent archive review, error and cost accounting, drift and incident checks. Collect later descriptive outcomes. | Reproducible stage report, owner decision and unchanged policy until explicit revision. |

**Why this order.** A uses a narrow, deterministic path all the way to a reader.
It tests whether the data can support a claim before paying to discover thousands of
them. Model and hybrid interfaces arrive early for replay. Production semantic ranking
waits for the P1 comparison. Automatic proposal generation comes after the reader can
explain a decision. Replay and authorization tests start at 00 and run throughout.

## Design choices under pressure

| Question | Decision and tradeoff | Revisit when |
| --- | --- | --- |
| Rewrite or extend? | Keep one Python deployment and scheduler, with new domain logic under `src/news_agent/discovery/`. Use adapters for existing V2 observations and reads. This keeps operations simple but shares CPU. | Measured ingestion or search load breaches the existing alert latency or memory budget after throttling. |
| Separate vector or graph database? | PostgreSQL plus pgvector, indexed edges and bounded joins. One transaction can bind a revision, permission and correction. Extra indexes increase write cost. | Profiled plans at the expansion size miss read targets despite query and index changes. |
| Full snapshots or live search? | Keep compact immutable reviews plus queryable passage and case history. New search sees eligible evidence before a review. Two reference types require explicit binding. | Review only after confirming that all prior replies and benchmark comparisons can survive a different retention policy. |
| Extract every document with an LLM? | Parse identifiable facts and keep unresolved spans private. Use Decisions on eligible mechanism changes only. Lower spend sacrifices some linguistic recall. | Independent archive audits isolate systematic extraction misses and a bounded challenger improves unseen recovery. |
| One agent or many? | One main agent with restricted tools and explicit owner commands. Keep external analysis separately attributed. | Add orchestration only if measured failures cannot be corrected by tool design or routing. |
| Optimize velocity or precision? | Accept sparse output and count abstentions. Preserve the thresholds even when the trial is quiet. | A complete comparison diagnoses missed independent mechanisms. A policy change requires a fresh holdout. |

## Implementation ownership

| Boundary | Proposed change | Keep stable |
| --- | --- | --- |
| Ingestion and storage | Reuse source parsing, cooldowns and reviewed host rules. Own new data contracts, policies and SQLAlchemy models under `src/news_agent/discovery/`. Register them with Alembic. | Legacy article, observation, delivery and projection identifiers. |
| Scheduler | Register bounded discovery jobs in [jobs.py](../src/news_agent/scheduler/jobs.py). Use a single database lease per job and scope, a generation number to reject stale completions and a committed cursor for restart. | Existing polling cadence and alert workers. One active sender per channel. |
| Research | Keep fact extraction, mechanism matching, vote validation, thesis transitions and ranking as deterministic functions around explicit provider and repository boundaries. | The V2 materiality and alert payloads, budgets and ranking formulas. |
| Readers | Add discovery handlers beside [V2 reads](../src/news_agent/v2/reads.py). Register the same typed arguments in MCP, CLI and the main-agent tool allowlist. | The five current schemas, exact evidence references and existing Telegram command meanings. |
| Owner actions | Keep private checkpoints, callbacks, rating and receipt handling in the bot and scheduler. Share only an approved review reference with the reader. | Private owner checks, unrelated memory and general chat. |
| Evaluation | Add discovery cases alongside [current evaluation fixtures](../tests/evaluation/) and a separate paired runner under `src/news_agent/evaluation/`. | Existing replay inputs and the control’s notes, ranking and historical labels. |

On a normal cycle collect revisions, invalidate dependencies immediately, then
process changed facts and theme candidates every 15 minutes. Reconcile archives
and rescan the eligible window nightly. For the trial, seal one review at the
18:00 New York cutoff on each predeclared session. A delayed vote belongs to
the next eligible review. Preparation and provider calls run outside database
locks. Commit only when the original generation and authorization still match.

## First mergeable increment

Create a versioned, offline optical fixture pack and a coverage manifest validator.
Include two exchanges, three independent disclosures, a duplicate, a different order,
a withdrawal, late import, lost access and an outage. Assert the old six-company
control is byte-for-byte unchanged. Publish the gap report before adding a live
source. The first PR needs no production configuration, model key or migration.
