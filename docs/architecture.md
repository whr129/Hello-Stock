# Hello Stock architecture

## Personal daily digest

```text
RSS feeds → scheduler → article deduplication → dated PostgreSQL revisions
                                                    ↓
                            current allowed headlines in the past 24 hours
                                                    ↓
                          text + available pgvector candidates → copy checks
                                                    ↓
                            one optional topic, a question and up to 3 links
                                         ↙                       ↘
                           private Telegram /digest       local MCP get_daily_digest
```

The [scheduler](../src/news_agent/graph/nodes.py) stores changes. The
[report](../src/news_agent/digest.py) reads a consistent snapshot. Both
publication and observation must fall inside the window. It excludes withdrawn,
superseded, disabled, private, undated and reconstructed history. The MCP
caller can only narrow its feed list at startup. A query cannot widen that scope.

The [matcher](../src/news_agent/v2/theme_candidates.py) checks candidate copies
against a direct anchor. A vector hit alone cannot hide a story. The digest
also folds duplicate display cards. For a lead, three distinct titles from
three link hosts must share a two-word phrase. News sites can syndicate the same
announcement. Counts describe visible story groups, never verified events.

[Telegram](../src/news_agent/bot/research_chat.py) checks the owner in a private
chat and saves item references. Quoted replies recheck access and revision
identity. A withdrawn or replaced item cannot silently reopen a different story.
The local tool returns the same rendered report without chat reply instructions.
Neither reader runs the scheduler, starts a model call or enrolls a theme.

See the [setup and demo](../README.md) and [decision record](experiments-and-retirement.md).

## Historical systems and operating notes

The remaining sections describe earlier releases and opt-in integrations.
Old rollout steps and deferred work are historical context. Existing migrations,
reader permissions and delivery gates remain intact.

[Migration and operating status](v2-migration-report.md) · [Evaluation protocol](v2-benchmark.md) ·
[Data infrastructure review](../reports/eval/data-infrastructure-20261225.md)
· [Collection reliability and next experiments](collection-reliability.md)

[Offline technical guide](../reports/hello-stock-architecture.html) · [Deployment](ci-cd.md) · [V1 archive](v1-archive.md)

## What runs where

```mermaid
flowchart TD
    Defaults[Bundled 100 companies] -->|First start with no existing list| Registry[(Company registry)]
    Registry -->|Issuer ID and ticker| Verify
    Registry -->|Dated aliases| Attribution[Event attribution]
    Store --> Attribution
    Registry -->|Names and symbols| Leads
    Registry -->|Private lookup| Chat
    Issuers[20 issuer feeds] --> Verify[Check owner, URL, publication time and text]
    Public[Public news and macro feeds] --> Clean[Clean text and links · resolve feed revisions]
    Clean --> Store[(PostgreSQL · articles and evidence revisions)]
    Verify --> Store
    Clean -->|Opted-in news| Copies[Exact copy check · hybrid story grouping]
    Copies --> Store
    Store -->|Current public news| Match[Hourly theme scan]
    Match -->|Three distinct news hosts| Candidates[(Private theme candidates)]
    Store --> Gate{Fresh alert evidence? 9 eligible issuer feeds}
    Gate -->|Yes| Group[Group by event and remove copies]
    Group -->|New facts| Decide[Alert decision and budget check]
    Decide -->|Immediate| Guard{Delivery checks pass?}
    Guard -->|Yes| Outbox[Durable outbox] --> Chat[Private Telegram chat]
    Decide -->|Routine or ignore| Audit[(Decision history)]
    Runs[(Archived research runs)] --> MCP[V2 MCP on VPS] --> Bot[Historical replies]
    Chat --> Agent[Main agent · five research skills]
    Agent --> Read[Private discovery MCP] --> Views[(Restricted issuer views)]
    Views --> B[Deterministic shortlist or coverage gap]
    B -->|Default| Chat
    B -->|Eligible and enabled| C[Agent chooses within shortlist]
    C --> Recheck[Validate choices and recheck evidence] --> Chat
    Bot --> Chat
    Price[Historical prices] --> Replay[Offline evaluation]
    Runs --> Replay
    Leads[GDELT headline matching] -->|Same grouping within its own scope| Discovery[(Observed links)]
    Discovery --> Filter[One lead per story · local ranking B or B2]
    Filter -->|Owner request · unverified section| Chat
    Discovery --> Priority[Opening priority · Decisions or local fallback]
    Priority -->|Selected · approved publisher only| Page[Check access, headline, date and body]
    Page -->|Cited action · optional Decisions check| Private[(Private event receipts)]
    Store -->|Recognized issuer releases · local only| Private
    Private -->|Recheck revisions and permissions| Groups[Group matching events and flag conflicts]
```

| Component | Job | Boundary |
| --- | --- | --- |
| [Company registry](v2-data.md#company-registry) | Share one dated list across collection and Telegram. | Industry and keyword hints never confer source rights or verified coverage. |
| [Collection](v2-data.md) | Preserve dated source evidence and corrections. Match each release to its issuing company. The [20 feeds](v2-data.md#direct-issuer-collection) include 11 for collection only. | A headline match alone proves nothing about an issuer. |
| [Alerts](market-research/alerts.md) | Decide whether a new event warrants an interruption. | Independent of roster membership, price data and report schedule. |
| [Historical research](v2-scoring.md) | Preserve completed research runs and their references. | No scheduled scoring or snapshot generation. |
| [Search](v2-capture.md) | Combine text and optional vector results for research and theme review. | Similarity alone cannot establish ownership or change a score. |
| [Private discovery](v2-capture.md#discovery-and-search) | Group copies and surface shared actions or recurring phrases. | A candidate cannot authorize a theme, change rankings or trigger a message. |
| [MCP](v2-mcp.md) | Read V2 results or query the separate dated discovery catalog. | No refresh, model call, message send or market quote. Keep access on the VPS until Tailscale. |
| [Telegram](v2-telegram.md) | Deliver urgent alerts, summarize daily changes when enabled and answer private follow-ups. | Replies use the saved evidence version. General chat and admin commands stay separate. |
| [Evaluation](v2-replay.md) | Compare prior rankings with later market outcomes. | Price sampling is opt-in. Replay cannot send alerts or tune live policy. |

## From V2 to dynamic reports

The [V2 daily renderer](../src/news_agent/scheduler/reports.py) remains available
for compatibility and requires a completed run for the report date.
Scheduled delivery stays paused.
Owner requests use the [five skills](discovery-interfaces.md#skill-catalog)
and [seven MCP tools](discovery-mcp.md). Ranking B works without model calls.
[Ranking C](discovery-interfaces.md#telegram-activation) is wired for requested
daily and weekly reports. It stays disabled pending paired evaluation. Both read versioned
evidence at a fixed cutoff even if there has never been a report.

Older replies stay pinned to the [original archive](discovery-migration.md#retire-snapshot-dependencies).

## Fast market alerts

Group reports about **one event**, never the whole ticker or industry. Syndicated
copies would otherwise look like independent confirmation. A timestamp edit
does not justify another paid judgment. A substantive correction can.

Only an immediate decision can enter the outbox. With default delivery limits,
require confidence of at least 0.70 and evidence at most 30 minutes old from
one trusted primary source or two trusted publisher domains. Recheck access,
freshness, cooldown, quiet hours and the hourly cap before sending. The model's
`daily_report` label stays in the audit. Daily research is requested separately.
A reply retrieves citations.

## Release checks

Use `python -m news_agent.v2.health` inside the application environment. The command
reads aggregate state only. Inspect feed gaps, unassessed events, budget reservations,
failed jobs and unresolved delivery before changing feature switches.

For this upgrade, verify `MARKET_ALERT_STRICT_SOURCES=true` and
`MARKET_PRICE_PIPELINE_INTERVAL_SECONDS=0` in the effective environment.
Older explicit values override both defaults. Direct issuer collection needs
`CHANGE_CAPTURE_ENABLED=true` and `ISSUER_FEEDS_ENABLED=true`. Check that
`V2_TELEGRAM_ENABLED` and `V2_REPORTS_ENABLED` are on for evidence replies
and the summary renderer. Keep `DAILY_RESEARCH_REPORT_ENABLED=false`.

Daily delivery requires verified coverage, reviewed previews and explicit opt-in. Existing
alerts use their own [policy](market-research/alerts.md). Manual research, chat,
memory and shared tables remain supported independently.

## Deferred work

### Data sources and evidence access

- **Automatic company expansion** is future work. Keep new names from headlines
  as leads until issuer identity, ticker and aliases can be validated. Preserve
  the 149-company limit and keep source permissions separate.
- Use the 100-company discovery pool to identify missing direct feeds in a future
  review. Keep current matches as leads only. Validate ownership, timestamps,
  text quality and duplicates before adding a publisher.
- Add [permitted evidence search](v2-mcp.md#planned-evidence-search) over
  dated revisions. Keep exact references for replies and replay.

### Other deferred work

- Keep Telegram single-user for now. Before adding another user, separate operator
  and reader permissions, require per-user delivery consent and test isolation of
  memory, private sources, reply history, feedback and delivery retries across users.
- Configure Tailscale before connecting Codex. Assess a private proxy only if needed.
- Add a cost-control dashboard to observability. Track monthly limits, actual and
  reserved spend, cost per useful result and overruns by service.
- Revisit recursive tuning only after human calibration and an untouched test period.
- Reconsider a Go or Rust listener only if measured latency or memory warrants it.
- Keep deeper financial analysis, private thesis tracking and broader paid source
  coverage separate from routine alerts.
