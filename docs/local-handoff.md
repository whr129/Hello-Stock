# Hello Stock · local session handoff

Take over the remaining P0 and P1 work on `whr129/Hello-Stock`. Start by verifying the local checkout and live system read-only, then continue the engineering and evaluation work below. Preserve any local changes. The GitHub repository is the shared source of truth. This file contains no credentials or user records.

## Current cleanup

The separate evaluation roster, periodic V2 scoring and snapshot job, and fixed
20-session protocol are retired in the current cleanup. Preserve archived V2
records and exact replies. Use one production roster with verified and
discovery-only coverage. Evaluate components continuously under the existing
budget and source-access rules. No waiting period or offline sample determines
production membership. Paid activation and new notifications remain separate.
Verify the deployed revision before treating this local change as live.

## December 29 checkpoint

Start by fetching current `main`. The earlier cloud handoff ended at #66.
The local session checked production read-only and ran the nine-feed aggregate
audit. The production application was at #49 on `0013_source_poll_health`.
A published image does not confirm a promotion. Recheck live state on the next
authorized maintenance pass. Keep the operator report and any private records
outside Git.

| Change | What is ready | Boundary |
| --- | --- | --- |
| [#68](https://github.com/whr129/Hello-Stock/pull/68) | Bounded catch-up and correction rotation | Poll success cannot establish inventory completeness |
| [#69](https://github.com/whr129/Hello-Stock/pull/69) | [Dedicated discovery reader and private preview](v2-mcp.md) | Separate credentials and view-only grants required |
| [#70](https://github.com/whr129/Hello-Stock/pull/70) | [Persistent provider reservations](discovery-data-design.md), unknown-cost holds and reauthorization | Injected provider boundary only. No launch or spending |
| [#71](https://github.com/whr129/Hello-Stock/pull/71) | [Reviewed source enrollment and scheduler](discovery-engineering.md#issuer-capture-runtime), schema `0019` | Explicit roster pin. Incomplete coverage. Nine existing issuer feeds only |
| [#72](https://github.com/whr129/Hello-Stock/pull/72) | [Guarded writer cutover](discovery-migration.md#r3-database-writer-fence), schema `0020_theme_writer` | Legacy by default. The operator must drain writers before switching |
| [#73](https://github.com/whr129/Hello-Stock/pull/73) | [Scheduler trace diagnostics](collection-reliability.md#operator-checks) | Old trace rows do not prove a process is running |

The [December 29 evaluation](../reports/eval/discovery-controls-20261229.md)
covers the synthetic benchmark, deliberate failures and dated replay. Its
fixed-session evaluation protocol has since been retired. The disposable recovery rehearsal restored a synthetic `0013`
dump, applied all seven migrations, verified legacy writes and preserved the
test row through rollback. A production release still requires its own VPS
backup, restore, compatibility checks and authorization. Never downgrade a
populated discovery schema as a shortcut to roll back an application.

## Read-only recheck

1. Read the project's current AGENTS.md, `docs/architecture.md`, `docs/market-research/index.md` and `docs/market-research/evidence-grounding.md`. Use `docs/opportunity-discovery.md`, `docs/discovery-engineering.md`, `docs/discovery-migration.md`, `docs/discovery-verification.md` and `docs/discovery-evaluation.md` for the roadmap. The December 28 verification report in `reports/eval/discovery-verification-20261228.md` predates #63–#66.
2. Verify GitHub access and the existing SSH configuration, tunnel endpoint and read-only database role. Inspect the deployed image digest, service health, migration revision, source poll health and enabled modes if authorized. A database tunnel alone may not grant host access. Report only safe status and version information. Never echo secrets or full environment, Docker configuration or connection strings.
3. With a fresh, verified read-only V2 connection already configured, run `psql -X -v ON_ERROR_STOP=1 -f scripts/audit-issuer-capture.sql` from the checkout. See `tests/evaluation/discovery/replay/README.md`. Share only the nine issuer rows and total. Report recent polls and current failures separately, excluded arrivals, original and revised counts, fraction within 30 minutes, median and p95. Preserve missing values. A December 25 sample saw activity on nine feeds but only one original arriving 43.3 hours late. That is historical context.
4. Give the owner a brief inventory of what is running, what is published, gaps and the next safe action. Continue independent development if credentials, service access or an owner decision blocks one step.

## Private discovery rollout

The [hourly news path](v2-capture.md#discovery-and-search) uses the existing
V2 writer in observe mode. Keep the separate issuer writer off until enrollment
and a controlled cutover. Private candidates and aggregate copy counts are the
only intended new production outputs. The [automatic approval path](discovery-data-design.md#prepared-automatic-approval)
is prepared for later activation. No paid discovery or new sends are enabled.

The [Telegram owner guide](telegram-upgrade.md) covers the single-agent skills,
private MCP reader, chat checks and pending roadmap. The MCP reader process
uses private mode independently of the scheduler writer.

## Remaining work

The following items remain pending for the issuer rollout.

- **Production baseline.** Follow `docs/ci-cd.md` for any authorized deployment. Verify the actual schema and volume, exact image revision, backup, isolated restore and rollback compatibility. Keep discovery off during initial promotion and verify V2 bot, scheduler, alerts and any already active MCP service. Avoid a second sender or duplicate polling. Never run tests, replay, or experimental jobs against the production tunnel.
- **Runtime engineering.** Preserve the isolated recording and voting paths. Before expanding capture, review rights on each additional source, test bounded retrieval and reconcile all revisions against an independent inventory. Measure admission recall and the receipt query on a realistic archive. The current adapter accepts one explicit product and commitment. It cannot establish broad no-hint discovery. Keep proposals, approvals, embeddings, ranking C and new messaging off. For an authorized model comparison, validate live pricing and wire compatibility, pin unchanged requests, use the durable spending boundary and recheck evidence, owner actions and the writer epoch before any publication. Demonstrate recovery from uncertain costs and provider failure. Check for missing capabilities against the engineering sequence before declaring P0 or P1 complete.
- **Real evidence.** Use a separate, permission-reviewed public-only snapshot and independently inventory every eligible primary release and revision, including omissions. Follow `tests/evaluation/discovery/replay/README.md` and `docs/discovery-verification.md`. Keep private data local. Do not copy production backups into evaluation. Compare unseen event families, identity errors, missed reversals, citation support, latency and cost. Capture, usability, correct approval and first cited report are separate clocks. Validate model quality independently. In the prior synthetic controls hybrid matched 7/7 positive pairs and recovered 12/12 required citations. A separate cross-period reversal still required the actual revised disclosure. These controls cannot establish real discovery quality or savings.
- **Ongoing evaluation.** Use the shared production roster, independently reviewed evidence and the remaining evaluation budget. Freeze inputs for each comparison. Preserve failures, quiet periods, corrections, prior exposure, review minutes, tokens and actual fees. Run recurring checks on the VPS. Keep ranking B unless a paired comparison validates C. The separate company cohort, fixed-session scorer and completion gate have been removed.
- **Decision.** Ask the owner to rate first appearances as Useful, Already knew or Irrelevant. Target at least 60% useful, under 10% repeats, at least 95% supported material claims and zero unresolved critical failures. Require independent review of missed events and approval quality. Incomplete data remains inconclusive. Use fresh industries and dates for no-hint and P1 comparisons. Continue delivery checks and 30/90/180-day outcome tracking. Respect the owner's separate authorization for deployment, source rights, spending and delivery. The documented shared $10 evaluation ceiling and $5 monthly production ceiling after launch do not grant new spending authority.

## Working agreements

Use focused PRs with a separate independent review for each one. Update regression tests and documentation, run the full suite with disposable PostgreSQL and pgvector, run Ruff and applicable evaluations, then merge green reviewed changes under the existing shipping instructions. Keep Git clean. Alert the owner about poor results, safety concerns, concrete blockers or decisions, and continue unblocked work. Return counts, denominators, charts, verified deployment status and remaining limitations. Distinguish synthetic, historical and prospective evidence.
