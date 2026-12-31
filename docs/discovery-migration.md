# V2 to discovery · upgrade and recovery

[Engineering sequence](discovery-engineering.md) · [Deployment controller](ci-cd.md) · [Acceptance gates](discovery-verification.md)

This checklist starts from `0013_source_poll_health`. Verify the actual head
before each release. The [offline checks](../tests/evaluation/discovery/README.md)
can run now. Migration 0021 introduced the inventory coverage check. Migration
0022 closes the [former ranking roster](#remove-the-separate-evaluation-roster).
0023 moves the existing headline list into the [company registry](v2-data.md#company-registry).
Before stopping services on 0022, the controller checks that the stored list
still matches the headline fingerprint and that names and tickers are unambiguous.
If blocked, review the configured list with the old release. Resolve any name
that identifies another company's ticker before retrying. A deliberate change
to matching fields creates a new fingerprint.
It keeps the same feed progress and matching fingerprint. The first registry
version takes effect at migration. Existing event links stay unchanged.
Verify the company count and official feed mappings with `/registry` and check
an old lead receipt. A downgrade restores the latest matching fields to the
cursor but discards registry version history and custom industry and keyword
tags. Preserve the backup before any downgrade.
[Verification](../reports/eval/discovery-verification-20261228.md) used
disposable databases. The discovery runtime remains disabled. Upgrading to
0018 retains the coverage view grants. An isolated downgrade from 0018
requires reapplying them. The [existing operating procedure](ci-cd.md#promote) governs
production. No migration is authorized by checking off a design task.

## Isolate the change

Keep one PostgreSQL database, the existing bot, scheduler and MCP processes,
and the existing immutable image workflow. No second live polling bot or competing
sender. Add private tables outside the reader grants. Keep approval state and
financial decisions durable across process restarts. No new external infrastructure
is needed to begin.

| Existing asset | Migration treatment |
| --- | --- |
| Sources, articles, V2 observations and event revisions | Reference admitted immutable revisions. Never rewrite existing IDs, source ownership, timestamps or stored evidence. Restricted new inputs must pass rights checks before persistence. |
| 20 issuer feeds and 100 headline names | Join by stable issuer ID into one roster. Review each direct source for verified status. Headline membership alone stays discovery only. Retire the separate ranking roster and its periodic scoring and projections. Preserve historical replies and independent alert eligibility. |
| V2 candidates, approved themes and company links | Import as provenance or comparison fixtures only. Require new independence, issuer and vote checks before discovery publication. Mark manual seeds. Never send a backfill notification. |
| Projection runs, saved replies and older scores | Keep V2 run keys and the five tools intact. Discovery reads use a separate namespace. Link versions by references where verifiable. Do not synthesize historical scores, receipts or checkpoints. |
| Existing alerts, daily reports, feedback, chat and memory | Preserve routes and settings. Keep paid research and daily delivery paused where already paused. Only one scheduled summary writer per owner and date. Disjoint research feedback keys. |
| Prices and prior benchmark results | Keep offline, source-labelled and separate from new discovery credit. No scheduled quote dependency. |

## Storage compatibility

Keep the [existing V2 mappings](../src/news_agent/v2/models.py) intact.
Register new `discovery_*` tables on the shared SQLAlchemy Base in
`news_agent.discovery.models` and import them in Alembic. Names in the right
column below omit that prefix. Each physical table has one mapping.

| Stage and existing records | New tables and import rule |
| --- | --- |
| R1 · `universe_versions`, `universe_members`, source registry | `companies`, `roster_members`, `source_policies` and `coverage_intervals`. Resolve issuer and effective dates first. Enforce one status per issuer and roster version. Never inherit permission from membership. |
| R2 · Articles, `market_observations`, `source_cursors` | `article_revisions`, `passages`, `checkpoints`. Reference admitted revisions by source, provider ID and revision hash. Store original availability and permitted spans. Keep independent import cursors. |
| R2 · `event_revisions`, `event_evidence`, `event_issuers` | `event_revisions`, `event_evidence`, `event_companies`. Preserve legacy IDs as provenance. Key evidence by revision, field, passage and relationship. Include role in each revision–issuer link. Quarantine fields without a verifiable passage. |
| R3 · `themes`, `theme_events`, `theme_companies` | `theme_revisions`, `theme_events`, `theme_companies`. Key by mechanism and revision, then event revision, field and stance or dated issuer role. Link each exposure to its supporting fields. No imported approval. |
| R3 · `event_assessments`, `research_budgets` | Separate `decisions`, `reservations`, `owner_actions` and `generations`. Bind votes to evidence and policy. Enforce unique request keys and append changes under the [committed generation](discovery-data-design.md#3-storage). Never copy balances or votes. |

Create primary keys, foreign keys and uniqueness checks on empty tables before
import. Stage unresolved rows separately. Validate links, non-overlapping
effective intervals and counts before R4 grants access to restricted views.
Rollback removes new grants and stops new writes. Preserve both histories.

## Release checklist

Each expansion is additive. Assign the actual next Alembic revision from the
then-current head. Deploy small migrations separately from long data jobs.
The “off” action is the first response to a bad rollout.

| Release | Dependency and changes | Advance only with | Immediate fallback |
| --- | --- | --- | --- |
| R0 · Baseline | Freeze legacy commands, five schemas, responses, alert rules, reports and replay. Inventory consumers and prepare a second fixture with zero completed runs. | Passing legacy checks, restore rehearsal, isolated fixtures, no sends or charges. | Discard rehearsal environment. |
| R1 · Register | Add dated roster, permissions, source intervals and stable issuer mappings. | Both exchanges, two disjoint statuses, unchanged production membership. | Leave enrollment off. |
| R2 · Capture | Add revisions, passages, cited event fields, links and checkpoints. Start with one approved shadow source. | Bounded retry, archive reconciliation and no duplicate polling. | Pause the new collector. Keep checkpoints. |
| R3 · Derive | Add hybrid indexes and cost ledger. [Switch theme writers](#switch-theme-writers) before live derivation. Replay fixture vectors, proposals and Decisions votes. Build versioned links, committed read boundaries and suspension locks. | Dedup rules, late arrivals, permission changes, withdrawal safety and budget concurrency pass offline. | Stop derivation and paid work. Keep vetoes, history and liabilities. |
| R4 · Read | Harden authentication and fallback. Add restricted views, the [discovery catalog](discovery-mcp.md), CLI and export. Package [five skills](discovery-interfaces.md#skill-catalog), register read-only profiles and preview B on both triggers. | [A packet](discovery-verification.md#walkthrough-a) from an empty run archive, exact citation parity and denied requests blocked. | Hide the new route, remove added grants and keep V2 serving. |
| R5 · Component evaluation | Benchmark Dedup D. Calibrate proposals and approval. Compare ranking C with B on the same pins. Rehearse failure, owner controls and simulated receipts. Freeze each comparison and retain its denominators and missing evidence. | [Dedup checks](discovery-verification.md#p0-deduplication-benchmark), [ranking comparison](discovery-verification.md#ranking-b-and-c), coverage audit and independent usefulness review. No real sends. | Switch C off first. Stop proposals or publication independently. Retain costs and misses. |
| R6 · Broaden | Version roster changes. Test unseen industries. Compare P1 passage ranking, dated peers, explanations, private checkpoints and change attribution separately. | Reviewed source coverage, independent P1 comparisons and new baselines where versions differ. | Disable failed features without backdating the roster. |
| R7 · Cut over | Move authorized reads first. Rehearse both report triggers, controls, ratings and delivery ledger. Drain old sends before enabling any new schedule. | [Delivery checks](discovery-verification.md#release-decisions), explicit opt-in per channel, no competing sender and verified rollback. | Pause proactive research, reconcile unknown sends and keep safe reads available. |
| R8 · Retire | Complete the [snapshot retirement checks](#retire-snapshot-dependencies) after cutover. Preserve historical references. | Zero current consumers of projections and no regression in scoring, history, coverage or alerts. | Keep the compatible reader and writer available until recovery is proven. |

**Proposed controls.** Default all new workers and reads off. Allow
`DISCOVERY_MODE=off|capture|shadow|private`. Capture admits sources. Shadow adds
derivation and preview. Private allows authorized reads of approved results.
Keep publisher fetches, generative proposals, optional extraction, Decisions,
vector builds, ranking C, reader exposure and notifications independently
disabled until authorized. A missing or inconsistent setting fails closed.
Owner pause and per-theme locks override config on every restart. No mode
turns on production money or sends by implication.

**Hybrid fallback.** Record the matching version and vector availability on
each run. If vectors fail, keep exact and full-text checks with the same
structured rules. Preserve unresolved pairs for replay without extra support
credit. Never silently mix fallback results into a credited hybrid comparison.
No rollback changes earlier event revisions or replays a first notice.

Before release approval, only the isolated evaluation environment can reserve
against the $10 total. Create and enable the new $5 UTC-month production
allowance only after approval. Count ranking C, proposals, optional extraction,
Decisions and embeddings against the same ceiling. B and MCP require no paid
calls. Test that a production discovery worker cannot reserve from the
evaluation, legacy scoring or alert ledger. Block outbound calls on an
environment or purpose mismatch.

## Switch theme writers

- [ ] **R2** · Separate the [uncertain-item capture rule](../src/news_agent/v2/capture.py)
  from `THEME_DISCOVERY_MODE`. Preserve source opt-in, limits and eligibility.
  Verify the same allowed observations arrive with the legacy worker disabled.
- [ ] **R3** · Record the V2 mode, drain the [legacy job](../src/news_agent/scheduler/jobs.py)
  and disable its writes and [manual approvals](../src/news_agent/v2/theme_review.py)
  before starting discovery derivation on that database. Set
  `THEME_DISCOVERY_MODE=off`. Reject `observe` or `publish` combined with
  `DISCOVERY_MODE=shadow|private` at startup and on lease acquisition. Test
  overlapping releases and a stale worker finishing after the handoff.
- [ ] Keep V2 review list and search available for history. Decouple the
  existing `/themes` read setting before disabling its writer. Preserve prior
  visibility, label the last publication time and withhold invalidated claims.
  At R7 route authorized current reads to approved discovery themes, retaining
  pinned V2 replies. The private operator CLI handles new controls.
- [ ] **Recovery** · Stop and drain discovery before restoring a prior V2 mode.
  Require equivalent withdrawal and veto checks or keep theme writes offline.
  Retire the legacy write setting at R8 after the rollback drill.

The bot commits owner actions and the scheduler commits approvals under the
same lock order, owner before mechanism. Recheck the pause epoch, suspension
and expected revision after acquiring the locks. A prior veto blocks commit.
A later veto cancels queued positives in the same transaction. Recheck at
dispatch and reconcile any attempt already handed to Telegram.

## Continuous evaluation

Use private tables under the same prefix. Deny MCP access. Start with empty
records and isolated rehearsal data. Never infer historical receipts.

| Before use | Durable identity and restart rule |
| --- | --- |
| R5 · `cohorts`, `prices` | Freeze first approval per evaluation cohort and stable mechanism, including basket, direction, milestones, policy and benchmark versions. Append prices by instrument, session and source revision. |
| R5 · `outcomes`, `adjudications` | Key by cohort, horizon, measure and input revision. Append corrections with evidence and time. Unmatured or missing inputs remain explicit. |
| R5 rehearsal, R7 live · `outbox`, `receipts`, `review_periods` | Unique first notice per owner and mechanism. One summary per owner, schedule and period. Bind each monthly section once per owner and closed month to its weekly intent. Store policy version and attempt IDs. A changed policy cannot create a second send. |

Advance the delivery cursor and period coverage only in the confirmed receipt
transaction. Resume pending work by stable key. Reconcile uncertain attempts
before any retry. The sending process records the receipt for its own channel.

- [ ] R5 · Freeze first-approval time, supported basket, direction and reference
  choices in an evaluation-only record. Replay accepted and proposed versions
  against the same gold labels. Reconcile expected commercial milestones.
- [ ] R5 · Rehearse close-of-session outcomes, holidays, missing prices,
  delistings and late corrections. Use one version per comparison. No sends.
- [ ] R7 · Attach the [weekly quality section](discovery-monitoring.md#recurring-review-and-telegram)
  to the authorized weekly outbox. Confirm the monthly section appears once,
  including after a missed week or a restart. Keep delivery disabled until
  owner opt-in. Disabling price imports must leave discovery and reports usable.

## Remove the separate evaluation roster

Migration `0022_retire_focused_roster` records a retirement time and clears
the active flag on the former V2 subset. The old importer explicitly required
a focused selection for 1–499 members. Full legacy versions, historical
membership, evidence, completed runs and saved references stay intact.
The discovery roster and headline scope use separate tables and have no
500-company minimum.

After a verified backup and promotion, confirm that the old subset is inactive,
no new `research_projection` tasks start, and an existing receipt still resolves
to its original revision. Confirm headline collection and all 20 official feeds
separately. A schema downgrade restores the old active flag only if no replacement
is active. Keep the writers drained during rollback.

- [ ] Keep one production roster under 150 names. Preserve all existing issuer
  identities and historical evidence. Membership in an old evaluation sample
  grants no collection, scoring or alert privilege.
- [ ] Derive headline matching from the full roster and direct collection from
  authorized sources. Preserve one poll per source and independent alert rules.
- [x] Remove the periodic V2 scoring and projection job. Check that collection,
  correction handling, discovery and urgent alerts continue without it.
- [x] Remove health failures for an absent test roster or stale research projection.
  Report current source coverage and evidence readiness instead.
- [x] Delete the fixed-session scorer and its synthetic schedule fixtures.
  Retain component regression tests, historical results and continuous evaluation.

## Retire snapshot dependencies

The periodic snapshot writer is retired. Existing rows remain readable for
saved references and evaluation. This cleanup requires no historical data deletion.

- [ ] Trace [scheduler jobs](../src/news_agent/scheduler/jobs.py),
  [daily rendering](../src/news_agent/scheduler/reports.py), [V2 reads](../src/news_agent/v2/reads.py),
  Telegram commands, [saved references](../src/news_agent/v2/references.py),
  exports, health checks and retention. Mark retained V2 reads as archived data.
- [ ] Keep the five historical tools at `/mcp` and the seven current tools at
  `/discovery/mcp`. Discovery has no projection-table grants. Test the same
  evidence against empty and populated archives. A late approval cannot enter
  an already pinned request.
- [ ] Keep daily delivery paused. New scheduled and requested reports use the
  discovery skills. Preserve unique delivery keys and confirmed receipts.
  Old Telegram message IDs resolve to their original run and revision.
- [ ] Retain `ProjectionRun`, `RunItem` and `ThemeSnapshot` under existing
  permissions and retention for old references and replay. No table drops.
- [ ] On model failure use B. On a deployment failure use the reviewed rollback
  procedure and reconcile costs and deliveries. Preserve owner locks, corrections
  and historical timestamps. Never present an archived run as current research.

## Restartable history transfer

- [ ] On a disposable, sanitized copy inventory counts, eligibility, orphaned links,
  missing revision hashes and unknown times. Test a fresh install and an upgrade
  from a populated 0013 database. Compare known legacy outputs, including corrections.
- [ ] Select an immutable source-policy generation. Begin live capture of admitted
  updates before backfill. Freeze the source revision high-water mark, a committed
  manifest and a job ID. Do not use a timestamp or maximum sequence ID as proof all
  earlier transactions finished.
- [ ] Walk that manifest by stable key in batches of 100 initially. Use a unique
  source, revision and transform version. In each transaction validate policy,
  write history with actual availability, record exclusions and persist the last
  committed key. Use conditional updates so a backfill never replaces a newer live
  revision. Crash before and after commit, resume twice and compare hashes.
- [ ] Never fetch historical text from the current mutable article and claim it
  was known earlier. Mark truncation and unknown rights. No approval call, alert,
  novelty, lead-time credit, feedback or delivery from imported history.
- [ ] Replay the tail and reconcile all inputs by issuer, document and revision.
  Require **input = admitted + duplicate + excluded + unresolved** with distinct
  reasons. An unresolved required item blocks coverage. Verify a sample against
  original archives and prove a second pass adds no duplicate events or links.
- [ ] Preserve the original source revisions when multiple V2 records resolve
  to one event. Check same-day distinct orders, later amendments, ambiguous
  pairs and corrected merges against the [deduplication rules](discovery-data-design.md#deduplication).
  Replay archived changes without proposal calls or notifications.
- [ ] Keep discovery reads hidden until revocation, pinned history, alternate
  readers and the independent audit agree. Deliberately fail one source and show
  the unaffected paths still work. End the shadow only by explicit promotion.

## Production deployment for each release

Extend the [deployment controller](../scripts/deploy-production.sh) in stages.
Test upgrade and same-schema recovery against both present and absent optional
tables. A missing table for an enabled feature blocks promotion.

| Required by | Release check |
| --- | --- |
| R3 before any paid work | Extend both drain checks to block active votes and open or uncertain reservations. Prove each enabled discovery job advances its own cursor or records a successful empty poll. A legacy job cannot satisfy this check. |
| R4 before reader access | In the built image load all five skills from `/app/skills/<name>/SKILL.md`. Compare digests, profiles and tool allowlists with the reviewed manifest in CI and at startup. Reject missing or changed files. Probe authorized and denied requests on both `/mcp` and `/discovery/mcp`. Verify disabled routes stay closed. |
| R7 before first send | Extend the drain checks to notices, daily and weekly sends, including attached monthly periods. Block sending or unknown attempts and inconsistent receipts. Rehearse restart after send and before confirmation without a duplicate. |

Cover each blocking state and its resolved counterpart in controller tests.
Run the checks again after writers stop. Resume a queued intent only after
revalidating permissions, policy and owner state.

1. **Plan.** Record image digest and commit, schema and volume identity, active
   service set, migration lock and duration estimate, available disk and RAM,
   maintenance window and known-good recovery path. Record enabled flags and
   existing alert latency, errors, source counts and resource baselines. Reconcile
   active jobs, pending reservations and unknown receipts. Do not rewrite stale
   traces as successful jobs.
2. **Rehearse.** Restore into an isolated database, disable all outbound actions
   and verify permissions, pgvector, migration time, ledger balances and read
   parity. Confirm a compatible forward repair exists before a schema change.
   Test indexes on representative volumes and defer large builds from the short
   writer pause. Keep costly population out of Alembic.
3. **Protect.** Follow the [VPS-only backup procedure](ci-cd.md#vps-only-backups).
   Hold the host lock, stop writers and leave PostgreSQL online. Read the fresh
   dump, restore it into an isolated container and verify the schema revision
   and checksum before migrating. Halt on failure. All new copies share the
   VPS failure risk.
4. **Promote.** Use the published main digest at the matching revision. Apply
   migrations once. Verify a single expected head, identical database and volume,
   service revisions, fresh scheduler progress, authorized MCP read and rejection
   of unauthenticated access. Configure new reader grants separately. Start with
   discovery disabled, then one release stage at a time.
5. **Prove.** Check the next complete issuer and fast poll, pending corrections,
   unresolved payments and receipts, legacy replies on permitted fixtures, owner
   authentication, source-level failures and committed evidence lag. A successful
   process restart or a partial poll does not satisfy a coverage check.
6. **Recover.** Before schema change, resume the prior release only after checking
   the drain state. After migration, turn off new paths first. The controller permits
   [application rollback only at the same schema](ci-cd.md#failure-and-application-only-rollback).
   Use a compatible forward fix otherwise. For corruption restore separately,
   reconcile post-backup records, vetoes, rights, charges and Telegram receipts,
   then switch once. Never auto-downgrade or retry uncertain sends.

## Monitoring and stop conditions

These are proposed engineering thresholds to validate at R0 and freeze before
each measured comparison. They do not lower the product evidence gates.

| Signal | Initial check and response |
| --- | --- |
| Coverage and freshness | Compare expected vs captured revisions daily. Show p50/p95 publication-to-capture for precise timestamps only. A missed reversal or wrong issuer blocks that path immediately. Investigate after two missed scheduled polls. Catch up before declaring complete. |
| Throughput | Track queue age, retries, parser rejects, model holds, independent events, approval rate, reversals, support loss and queued notifications. A growing backlog for two cycles pauses expansion. Never drop a correction to clear a queue. |
| Latency | Proposed p95 under 2 seconds for a 20-item local read, under one collection cycle for correction propagation, and no more than 10% regression in existing alert p95 under matched load. Block reads synchronously on detected invalidation. Compare identical fixtures under both builds. |
| Dynamic reads | Track evidence lag, partial reads, pin mismatches, B/C use, fallback reasons, per-skill latency, denied reads and current requests hitting the archive. Halt cutover on mixed versions, an authorization bypass or any stale current result. |
| Capacity | Track database size by table and index, weekly growth, locks, scheduler RSS, connection use and free space against [host limits](ci-cd.md#capacity-and-operations). Pause catch-up and vectors before the host falls below 10 GiB free disk or 768 MiB available RAM. Preserve the alert path. |
| Cost and delivery | Reconcile usage, reserves, actual and estimated cost daily. Stop new spend at the ledger ceiling. Alert the operator on an unknown charge or send. Count delivery delays, duplicates and veto rate. No silent retries. |
| Privacy and correctness | A denied row exposed, unsupported approval, stale permission or unresolved material withdrawal freezes affected publication and sending. Disable the new reader if scope is uncertain. Preserve minimal audit evidence and require incident review. |

Keep routine poll compaction separate from case history. Retain permitted
cohort inputs, decisions, transitions, withdrawals, outcomes and receipt keys
through the later of two reporting cycles or 180 days after approval plus
30 days for reconciliation. Extend unresolved cases through review. Preserve
active vetoes and first-notice keys for the mechanism's lifetime. Test all
three follow-up horizons. When rights expire, purge restricted text and
derived vectors, retain only permitted identifiers, hashes and times, and
record the gap. Aggregate logs without private content.
A separate queue, graph store, archive service or tracing vendor requires measured
need and a new operational review.

### R3 database writer fence

Migration `0020_theme_writer` installs an operator-controlled singleton owner and
monotonic epoch. Its initial `legacy / 0` state preserves legacy theme writes and
rejects live discovery theme writes. It adds no scheduler, provider call or mode
change. There is no test-database exemption. Disposable replay fixtures explicitly
switch ownership and acquire a lease inside their loopback-only, `safe_url`-guarded
root transactions. Fixture teardown rolls back both ownership and data, including
when child sessions commit savepoints.

Statement triggers protect inserts, updates, deletes and truncation on `themes`,
`theme_companies`, `theme_events`, `discovery_theme_revisions`,
`discovery_theme_events` and `discovery_theme_companies`. Each mutation
holds a shared lock on the owner row until its transaction ends. The operator's
`switch_theme_writer(expected_epoch, target)` takes the conflicting row lock,
waits for transactions already writing to drain, increments the epoch and rejects
an outdated expected epoch. Targets are `legacy`, `paused` and `discovery`.
Legacy binaries require no change to be fenced after cutover.

Before opting in, stop the legacy schedule and manual approvals, then switch to
`paused` in a short operator transaction and commit. Confirm the old processes
have drained. Set legacy discovery to `off`, select discovery `shadow` or
`private`, and separately switch the database owner to `discovery`. Give the new
worker that exact returned epoch. No code automatically adopts a later epoch.
The application runtime must not have write privileges on the owner row or
permission to invoke the operator switch function. Public function execution is
revoked. Grant only the applicable function to the selected worker.
Capture needs `EXECUTE` on `public.lock_legacy_capture()`. Shadow or private
writers need `public.acquire_discovery_theme_lease(bigint, text, text)`.
The restricted worker needs no direct access to the ownership row.
Use an application role that cannot disable triggers or alter protected tables.
A SQL caller can set its own PostgreSQL epoch setting. It coordinates trusted
writers. Grant mutation privileges only to those writers. MCP readers and
model-facing tools must never receive them. Revoking lease-function access alone does not prevent a
caller with table-write privileges from setting the epoch itself.

`discovery.ownership.acquire_lease` validates the modes and expected epoch inside
the caller's transaction. The lease holds the owner row until commit or rollback;
its epoch setting is transaction-local. Acquire again before publishing, with the
same expected epoch. Do not hold the lease over external model or network calls.
Pausing or switching ownership invalidates stale workers, even if their old
provider response arrives later. Evidence, budget and owner-veto checks remain
separate mandatory publication checks. The issuer adapter in capture mode runs
only while the owner is legacy. After switching, set `DISCOVERY_WRITER_EPOCH`
to the returned epoch on the shadow or private worker. Every source transaction
must acquire the lease before processing any arrival. An outdated worker records
a failure without advancing receipts. A reader alone needs no writer epoch.
The [approval worker](discovery-engineering.md#private-decisions-worker) requires
separate authorization and launch configuration. Proactive sending remains disconnected.

## Inventory coverage migration

`0021_inventory_coverage` appends the certification time to the restricted
coverage view and checks current feed identity. The upgrade preserves SELECT
grants. It creates no enrollment, grants, spending or coverage records.
Require the [VPS backup and isolated restore](ci-cd.md) before promotion.

The release controller rejects a saved 0020 bundle on 0021. If application
recovery is necessary after upgrade, keep capture and approval off and publish
a corrective build retaining migration 0021 with the last compatible application.
Use the regular CI and promotion workflow against 0021. The PR #78 reader
and Telegram regressions were rehearsed against 0021. Do not alter the saved
schema marker. A database recovery requires an isolated restore, reconciliation
of subsequent writes and confirmation of reader grants before resuming.

Recovery must also stop and drain discovery, switch to `paused`, and verify the
legacy withdrawal and veto behavior before explicitly restoring `legacy`.
Downgrading removes the fence and requires all writers to be stopped first.
