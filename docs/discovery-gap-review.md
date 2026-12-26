# Discovery engineering review

[Product](opportunity-discovery.md) · [Engineering plan](discovery-engineering.md) · [Upgrade runbook](discovery-migration.md)

Reviewed the [five documents in draft #50](https://github.com/whr129/Hello-Stock/pull/50) at
`3e484b7` against [application revision bac3aee](https://github.com/whr129/Hello-Stock/tree/bac3aee512236782313644081bc278e6b971a422).
The draft added documentation only. This review describes code capabilities, not the health of a live deployment.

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
    P --> R[Scheduled reports if enabled]
    P --> B[Offline replay]
    Q[Historical prices] --> B
```

The three company counts answer different questions. A lead is a reason to check a source.
An approved source can supply evidence. A ranking roster determines who competes in an experiment.
Using the same list for all three would change existing alerts and contaminate the control.

## Requirements traced to code

The acceptance sections in the linked product documents remain binding. The last column names
the observable result that is missing today. The [verification plan](discovery-verification.md)
turns these gaps into release checks.

| Requirement | Existing implementation worth keeping | Missing result |
| --- | --- | --- |
| [P0.1 Coverage](discovery-p0.md#1-coverage-and-source-quality) | [Roster review](../src/news_agent/v2/roster_review.py), [fixed issuer sources](../src/news_agent/v2/pilot_sources.py), [poll health](../src/news_agent/ingestion/polling.py) | A separate two-exchange cohort, rights by use, enrollment history, archive reconciliation and per-stage denominators. Success on an old item cannot close a gap. |
| [P0.2 Events](discovery-p0.md#2-business-events) | [Capture](../src/news_agent/v2/capture.py) versions observations, links prior evidence and groups by accession, release ID or exact text. | Split a document into economic claims. Preserve periods, scale and status. Merge accounts of the same order without merging different orders. Reverse one fact without losing the rest. |
| [P0.3 Themes](discovery-p0.md#3-theme-discovery) | [Discovery](../src/news_agent/v2/discovery.py) scans 1,000 observations over 48 hours for title pairs. [Review](../src/news_agent/v2/theme_review.py) creates an active version. | Identify an unseen mechanism across 7/30/90 days, distinguish independent commitments from copy volume, handle opposition, stale coverage, publication and reversal. |
| [P0.4 Beneficiaries](discovery-p0.md#4-beneficiaries) | [ThemeCompany and ThemeEvent](../src/news_agent/v2/models.py) link an observation, issuer and theme version. | Prove each link and its uncertainty, require the supplier’s own disclosure, show alternatives and keep the theme if no company qualifies. |
| [P0.5 History](discovery-p0.md#5-thesis-history) | [Timeline](../src/news_agent/v2/reads.py) deduplicates revisions within 128 runs and 366 days. | Reconstruct a claim through multiple quarters, including closure and recovery, even under frequent polling. Keep notes and saved review points private. |
| [P0.6 Brief](discovery-p0.md#6-research-brief) | [Projection](../src/news_agent/v2/projection.py) freezes coverage. [Ranking](../src/news_agent/v2/ranking.py) orders issuers within an industry. | Zero to two new ideas globally, correction section, next financial question, strongest alternative and separate outcomes for first review, quiet and incomplete. |
| [P1.1 Retrieval](discovery-p1.md#1-evidence-retrieval) | [Hybrid search](../src/news_agent/v2/discovery.py) fuses English full-text results with optional 1,536-dimensional observation vectors. | Retrieve late passages under a pinned cutoff, retain qualifiers and denominators, find contradictory revisions and keep original citations stable. |
| [P1.2 Attention](discovery-p1.md#2-attention-gaps) | [Universe members](../src/news_agent/v2/models.py) retain an issuer valuation date. [Replay](../src/news_agent/v2/replay.py) consumes offline comparisons. | Reproducible peer membership and dated measures. Missing analyst data must block a combined label. |
| [P1.3 Decisions](discovery-p1.md#3-decision-support) | [Research scoring](../src/news_agent/v2/scoring.py) reserves cost and validates materiality from an [alert-shaped client](../src/news_agent/alerts/openai_decision.py). | Seven inspectable judgments and an excluded alternative. Current materiality, urgency and legacy attention are different quantities. |
| [P1.4 Follow-ups](discovery-p1.md#4-research-follow-ups) | [Report service](../src/news_agent/scheduler/reports.py) uses a confirmed compatible delivery. | Separate one owner’s deliberate checkpoint from a completed review and a confirmed report. Diff facts and assumptions across compatible periods. |
| [P1.5 Delivery](discovery-p1.md#5-delivery-and-feedback) | [Replies](../src/news_agent/v2/references.py), [alert feedback](../src/news_agent/v2/feedback.py) and [Telegram reads](../src/news_agent/v2/telegram.py) already bind private actions. | Combine weekly and daily work, enforce a local-day allowance, reconcile unknown sends, identify the exact research item for rating or correction. |
| [Seven research tasks](discovery-mcp.md) | [Server](../src/news_agent/v2/mcp_server.py) and [reader](../src/news_agent/v2/reads.py) support five bounded calls. | Search before a run, traverse exposure, revisit a claim and compare dates. Limit both transport and fallback to authorized fields. |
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
