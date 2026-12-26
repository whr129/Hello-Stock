# V2 to discovery · upgrade and recovery

[Engineering sequence](discovery-engineering.md) · [Deployment controller](ci-cd.md) · [Acceptance gates](discovery-verification.md)

This checklist starts from `0013_source_poll_health`. Verify the actual head
before each release. All new schema groups, flags, commands and jobs described
here are planned. The [existing operating procedure](ci-cd.md#promote) governs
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
| Six ranked companies, nine issuer feeds, 100 headline names | Preserve the activated ranking roster, alert policy and headline limit. Store separately reviewed discovery membership. Do not activate a parallel `UniverseVersion` or insert discovery-only issuers into the legacy allowlist. |
| V2 candidates, approved themes and company links | Import as provenance or comparison fixtures only. Require new independence, issuer and vote checks before discovery publication. Mark manual seeds. Never send a backfill notification. |
| Projection runs, saved replies and older scores | Keep V2 run keys and the five tools intact. Discovery reads use a separate namespace. Link versions by references where verifiable. Do not synthesize historical scores, receipts or checkpoints. |
| Existing alerts, daily reports, feedback, chat and memory | Preserve routes and settings. Keep paid research and daily delivery paused where already paused. Only one scheduled summary writer per owner and date. Disjoint research feedback keys. |
| Prices and prior benchmark results | Keep offline, source-labelled and separate from new discovery credit. No scheduled quote dependency. |

## Release checklist

Each expansion is additive. Assign the actual next Alembic revision from the
then-current head. Deploy small migrations separately from long data jobs.
The “off” action is the first response to a bad rollout.

| Release | Dependency and changes | Advance only with | Immediate fallback |
| --- | --- | --- | --- |
| R0 · Baseline | Work 00. Freeze versions, commands, five tool schemas, representative permitted responses, schedule, report and alert policies. Prepare isolated replay. | Passing legacy tests, rollback rehearsal, no paid or external side effects. | Discard the rehearsal environment. |
| R1 · Register | Work 01. Add cohort, dated membership, source rights and interval tables with uniqueness and deny-by-default policy. Validate offline manifest before enrollment. | Both exchanges, no unknown owners, no overlap surprises, zero change to the V2 roster. | Leave discovery enrollment inactive. |
| R2 · Capture | Work 02–03. Add document, passage, fact and evidence relations, cursor generations and indexes. Admit one authorized source in shadow. Then cover the reviewed chain. | Bounded retry and archive reconciliation, no legacy duplication, all migrated rows accounted for. | Stop new collection and projection. Keep checkpoints. |
| R3 · Derive | Work 04–05. Add attempts and parent budget, mechanism and exposure links, case ledger, locks, review snapshots and dependencies. Start with recorded votes. | Idempotent replay, withdrawal invalidation, budget concurrency, no outward actions. | Stop derived workers. Preserve obligations, vetoes and historical gaps. |
| R4 · Read | Work 06. Add filtered database views, restricted role grants, typed reads, local export and MCP tools behind a flag. Verify same references through CLI, MCP and fallback. | [A packet](discovery-verification.md#walkthrough-a), denial tests and legacy parity. | Hide new tools and routes. Revoke added grants. Keep the V2 server. |
| R5 · Private trial | Work 07. Add automatic proposal and decision jobs. Use the isolated evaluation ledger, no provider keys in readers, no outbound bot. Freeze B schedule before collecting credited results. | Calibration gate and source audit. Then complete the predeclared B comparison. | Switch off new calls and publication. Preserve misses and charges. |
| R6 · Broaden | Work 08–09. Version every cohort addition. Append dated peer data and private checkpoints. Test hybrid, P1 judgments, diffs and attention independently. | C pass for expansion. Independent D decisions. New baseline on incompatible versions. | Disable the failed feature. Restore the last compatible reader and roster selection without backdating. |
| R7 · Deliver | Work 10. Add receipt, action, owner consent, notice and rating records. Rehearse in preview. Enable production spend and each channel only under separate owner decisions. | [E gates](discovery-verification.md#release-decisions), working pause, restore, reconciliation and no overlapping sender. | Pause proactive research, hold unknown sends, preserve corrections and on-demand reads. |

**Proposed controls.** Default all new workers and reads off. Allow
`DISCOVERY_MODE=off|capture|shadow|private`. Capture admits sources. Shadow adds
derivation and preview. Private allows authorized reads of approved results.
Keep the paid provider, vector build, P1 ordering, authenticated reader exposure
and each notification type as independent opt-ins. A missing or inconsistent
setting fails closed. Owner pause and per-theme locks override config on every
restart. No mode turns on production money or sends by implication.

Before release approval, only the isolated evaluation environment can reserve
against the $10 total. Create and enable the new $5 UTC-month production
allowance only after approval. Test that a discovery worker cannot reserve
from the evaluation, legacy scoring or alert ledger in production. Block
outbound calls on an environment or purpose mismatch.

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
  original archives and prove a second pass adds no duplicate facts.
- [ ] Keep discovery reads hidden until revocation, pinned history, alternate
  readers and the independent audit agree. Deliberately fail one source and show
  the unaffected paths still work. End the shadow only by explicit promotion.

## Production deployment for each release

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
3. **Protect.** Follow [encrypted backup handoff](ci-cd.md#encrypted-backup-handoff).
   Use the existing host lock, stop writers, leave PostgreSQL online, create a fresh
   dump, read the archive and verify the approved encrypted off-host copy by
   checksum before changing the schema. A checksum is separate from a restore
   rehearsal. Halt on failure.
4. **Promote.** Use the published main digest at the matching revision. Apply
   migrations once. Verify a single expected head, identical database and volume,
   service revisions, fresh scheduler progress, authorized MCP read and rejection
   of unauthenticated access. Configure new reader grants separately. Start with
   discovery disabled, then one release stage at a time.
5. **Prove.** Check the next complete issuer and fast poll, pending corrections,
   unresolved payments and receipts, legacy replies on permitted fixtures, owner
   authentication, source-level failures and new projection watermark. A successful
   process restart or a partial poll does not satisfy a coverage check.
6. **Recover.** Before schema change, resume the prior release only after checking
   the drain state. After migration, turn off new paths first. The controller permits
   [application rollback only at the same schema](ci-cd.md#failure-and-application-only-rollback).
   Use a compatible forward fix otherwise. For corruption restore separately,
   reconcile post-backup records, vetoes, rights, charges and Telegram receipts,
   then switch once. Never auto-downgrade or retry uncertain sends.

## Monitoring and stop conditions

These are proposed engineering thresholds to validate at R0 and freeze before
the trial. They do not lower the product evidence gates.

| Signal | Initial check and response |
| --- | --- |
| Coverage and freshness | Compare expected vs captured revisions daily. Show p50/p95 publication-to-capture for precise timestamps only. A missed reversal or wrong issuer blocks that path immediately. Investigate after two missed scheduled polls. Catch up before declaring complete. |
| Throughput | Track queue age, retries, parser rejects, model holds, independent events, approval rate, reversals, support loss and queued notifications. A growing backlog for two cycles pauses expansion. Never drop a correction to clear a queue. |
| Latency | Proposed p95 under 2 seconds for a 20-item local read, under one discovery cycle for correction propagation, and no more than 10% regression in existing alert p95 under matched load. Block reads synchronously on detected invalidation. Compare identical fixtures under both builds. |
| Capacity | Track database size by table and index, weekly growth, locks, scheduler RSS, connection use and free space against [host limits](ci-cd.md#capacity-and-operations). Pause catch-up and vectors before the host falls below 10 GiB free disk or 768 MiB available RAM. Preserve the alert path. |
| Cost and delivery | Reconcile usage, reserves, actual and estimated cost daily. Stop new spend at the ledger ceiling. Alert the operator on an unknown charge or send. Count delivery delays, duplicates and veto rate. No silent retries. |
| Privacy and correctness | A denied row exposed, unsupported approval, stale permission or unresolved material withdrawal freezes affected publication and sending. Disable the new reader if scope is uncertain. Preserve minimal audit evidence and require incident review. |

Keep the existing routine poll compaction rules. Do not store case history in
short-lived runtime logs. Keep dated case transitions and evidence for at least
two reporting cycles where permitted, test 90-day and 180-day follow-up availability
and disclose gaps. Retain vectors no longer than their source permission. Aggregate
operational logs without excerpts, private prompts, notes or message content.
A separate queue, graph store, archive service or tracing vendor requires measured
need and a new operational review.
