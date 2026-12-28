# Discovery engineering review

[Product](opportunity-discovery.md) · [Engineering plan](discovery-engineering.md) · [Upgrade runbook](discovery-migration.md)

Reviewed the [five documents in draft #50](https://github.com/whr129/Hello-Stock/pull/50) at
`3e484b7` against [application revision bac3aee](https://github.com/whr129/Hello-Stock/tree/bac3aee512236782313644081bc278e6b971a422).
The original draft contained only documents. The revised plan adds [offline
scoring and replay](../tests/evaluation/discovery/README.md) and [five skill
definitions](discovery-interfaces.md#skill-catalog). The runtime gaps below
still apply to V2. Live deployment health is outside this review.

## How the current application works

```mermaid
flowchart LR
    F[Public feeds] --> A[Source-scoped articles]
    I[Nine issuer feeds] --> A
    A --> U[Urgency assessment and outbox] --> T[Private Telegram]
    A --> O[Observation and event revisions]
    H[100-name headline screen] --> L[Private leads]
    O --> D[Title pairs and manual review]
    O --> P[Optional materiality and completed runs]
    N[Six-company Nasdaq pilot] --> P
    D --> P
    P --> M[Five read-only MCP tools] --> T
    P --> R[V2 scheduled summary reads runs directly] --> T
    P --> B[Offline replay]
    Q[Historical prices] --> B
```

These counts describe the existing system. The [target roster](discovery-engineering.md#company-coverage)
has two coverage statuses. Keep the six-company selection in the evaluation
manifest, independent of collection and alert eligibility.

## What changes for dynamic reports

| Current dependency | Required change |
| --- | --- |
| [Daily V2 renderer](../src/news_agent/scheduler/reports.py) calls `read_query` directly for completed market changes. The other renderer invokes `research.report`. | Route both new triggers through a versioned [skill](discovery-interfaces.md#skill-catalog) and the restricted MCP adapter. Disable old senders only at cutover. |
| [Harness MCP adapter](../src/news_agent/harness/mcp.py) supports allowlists. The [main tools](../src/news_agent/agent/tools.py) do not register these discovery skills. | Package the Markdown files in the image, validate their digests and register explicit read-only profiles. A document alone cannot execute a tool. |
| [Scoring and publication](../src/news_agent/scheduler/jobs.py) run in one periodic job. | Split their controls. Retire publication only after current reads work without the archive. Keep independent capture and alerts. |
| [Legacy replies](../src/news_agent/v2/references.py) depend on run and revision IDs. | Preserve historical resolution and test old messages. New comparisons use dated records, with private delivery state outside MCP. |
| [V2 ranking](../src/news_agent/v2/ranking.py) orders issuers inside each industry. | B ranks eligible cases globally. C can select from that list with checked reasons. Neither requires a saved report. |

## Requirements traced to code

The acceptance sections in the linked product documents remain binding. The last column names
the observable result that is missing today. The [verification plan](discovery-verification.md)
turns these gaps into release checks.

| Requirement | Existing implementation worth keeping | Missing result |
| --- | --- | --- |
| [P0.1 Coverage](discovery-p0.md#1-coverage-and-source-quality) | [Roster review](../src/news_agent/v2/roster_review.py), [fixed issuer sources](../src/news_agent/v2/pilot_sources.py), [poll health](../src/news_agent/ingestion/polling.py) | One two-exchange roster, rights by use, enrollment history, archive reconciliation and per-stage denominators. Success on an old item cannot close a gap. |
| [P0.2 Events](discovery-p0.md#2-business-events) | [Capture](../src/news_agent/v2/capture.py) groups by accession, release ID or exact text. [Hybrid search](../src/news_agent/v2/discovery.py) can retrieve similar observations. | Use [Dedup D](discovery-data-design.md#deduplication) to find cross-publisher matches. Apply structured rules to cited fields, distinguish updates from separate deals and preserve corrections. |
| [P0.3 Themes](discovery-p0.md#3-theme-discovery) | [Discovery](../src/news_agent/v2/discovery.py) scans 1,000 observations over 48 hours for title pairs. [Review](../src/news_agent/v2/theme_review.py) creates an active version. | Generate cited proposals from related events. Verify independent commitments before a separate Decisions vote. Derive momentum over 7/30/90 days. Preserve suspensions across aliases. |
| [P0.4 Beneficiaries](discovery-p0.md#4-beneficiaries) | [ThemeCompany and ThemeEvent](../src/news_agent/v2/models.py) link an observation, issuer and theme version. | Prove each link and its uncertainty, require the supplier’s own disclosure, show alternatives and keep the theme if no company qualifies. |
| [P0.5 History](discovery-p0.md#5-thesis-history) | [Timeline](../src/news_agent/v2/reads.py) deduplicates revisions within 128 runs and 366 days. | Reconstruct a claim through multiple quarters, including closure and recovery, even under frequent polling. Keep notes and saved review points private. |
| [P0.6 Brief](discovery-p0.md#6-research-brief) | [Projection](../src/news_agent/v2/projection.py) freezes coverage. [Ranking](../src/news_agent/v2/ranking.py) orders issuers within an industry. | Zero to two new ideas globally, correction section, next financial question, strongest alternative and separate outcomes for first review, quiet and incomplete. |
| [P1.1 Retrieval](discovery-p1.md#1-evidence-retrieval) | [Hybrid search](../src/news_agent/v2/discovery.py) fuses English full-text results with optional 1,536-dimensional observation vectors. | Retrieve late passages under a pinned cutoff, retain qualifiers and denominators, find contradictory revisions and keep original citations stable. |
| [P1.2 Attention](discovery-p1.md#2-attention-gaps) | [Universe members](../src/news_agent/v2/models.py) retain an issuer valuation date. [Replay](../src/news_agent/v2/replay.py) consumes offline comparisons. | Reproducible peer membership and dated measures. Missing analyst data must block a combined label. |
| [P1.3 Decisions](discovery-p1.md#3-decision-support) | [Research scoring](../src/news_agent/v2/scoring.py) reserves cost and validates materiality from an [alert-shaped client](../src/news_agent/alerts/openai_decision.py). | Seven inspectable judgments and an excluded alternative. Current materiality, urgency and legacy attention are different quantities. |
| [P1.4 Follow-ups](discovery-p1.md#4-research-follow-ups) | [Report service](../src/news_agent/scheduler/reports.py) uses a confirmed compatible delivery. | Distinguish a deliberate checkpoint, a generated answer and a confirmed delivery. Diff facts and assumptions across compatible periods. |
| [P1.5 Delivery](discovery-p1.md#5-delivery-and-feedback) | [Replies](../src/news_agent/v2/references.py), [alert feedback](../src/news_agent/v2/feedback.py) and [Telegram reads](../src/news_agent/v2/telegram.py) already bind private actions. | Combine weekly and daily summaries, keep first-approval pings uncapped, reconcile unknown sends and identify the exact research item for rating or correction. |
| [Seven read-only tools](discovery-mcp.md) | [Server](../src/news_agent/v2/mcp_server.py) and [reader](../src/news_agent/v2/reads.py) support five bounded calls. | Search before a run, traverse exposure, revisit a claim and compare dates. Limit both transport and fallback to authorized fields. |
| [Trial and release](discovery-pilot.md) | [Replay export](../src/news_agent/v2/replay_export.py), [shadow comparison](../src/news_agent/v2/shadow.py) and [answer evaluation](../src/news_agent/evaluation/runner.py) provide harnesses. | Compare discoveries, omissions, time, cost and prior exposure prospectively. A historical ranking or a fluent answer cannot establish earlier discovery. |

## Failure modes easy to miss in review

1. [UniverseVersion](../src/news_agent/v2/models.py) permits **one active version**.
   [Import](../src/news_agent/v2/universe.py) assumes Nasdaq, fingerprints the input and
   slices by cap. Activating a second cohort through this path would replace the control.
   [Capture](../src/news_agent/v2/capture.py) caches that membership per transaction.
2. [The issuer job](../src/news_agent/scheduler/jobs.py) asks for **three** items per
   feed. [The fetcher](../src/news_agent/v2/issuer_feeds.py) can stop at that limit
   before reaching the preceding item. After an outage there can be unseen releases
   behind a successful poll. A full archive check needs its own cursor.
3. A captured excerpt ends at **8,000 characters**. A missing qualification cannot be
   recovered from that revision by searching today’s mutable article. A later
   retrieval has its own observation time.
4. [Paid eligibility](../src/news_agent/v2/eligibility.py) excludes titles containing
   “award” and certain withdrawals. Reusing that as the collection filter would
   discard commercial contracts and reversals. A text match marked `direct` in
   generic capture also cannot establish issuer authorship.
5. [The scheduler](../src/news_agent/scheduler/jobs.py) attempts projections every
   15 minutes. At that cadence 128 runs cover roughly **32 hours** even though
   the request can span a year. Projection history alone cannot meet the thesis requirement.
6. [The MCP client](../src/news_agent/v2/client.py) currently wraps failures in
   `RuntimeError`. [The bot](../src/news_agent/v2/telegram.py) can then read locally.
   New reads must distinguish a transport outage from a denial. A broader bot database
   login must never turn an authorization failure into an answer.
7. [Periodic tasks](../src/news_agent/scheduler/jobs.py) propagate cancellation before
   closing a trace. [Health](../src/news_agent/v2/health.py) counts every running trace
   older than 15 minutes. Verify worker liveness independently before interpreting a
   historical row as active work. Never infer an unsent message from a stale trace.
