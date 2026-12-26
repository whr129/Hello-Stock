# Hello Stock architecture

This page describes the existing V2 application. The [discovery engineering
plan](discovery-engineering.md) and [migration checklist](discovery-migration.md)
describe the next release path. Its automatic approvals and notification policy
are design decisions, not active V2 settings.

[Migration and operating status](v2-migration-report.md) · [Evaluation protocol](v2-benchmark.md) ·
[Data infrastructure review](../reports/eval/data-infrastructure-20261225.md)
· [Collection reliability and next experiments](collection-reliability.md)

[Offline technical guide](../reports/hello-stock-architecture.html) · [Deployment](ci-cd.md) · [V1 archive](v1-archive.md)

## What runs where

```mermaid
flowchart TD
    Issuers[9 issuer feeds] --> Verify[Check owner, URL, publication time and text]
    Public[Public news and macro feeds] --> Store[(PostgreSQL · articles and evidence revisions)]
    Verify --> Store
    Store --> Gate{Fresh approved evidence?}
    Gate -->|Yes| Group[Group by event and remove copies]
    Group -->|New facts| Decide[Alert decision and budget check]
    Decide -->|Immediate| Guard{Delivery checks pass?}
    Guard -->|Yes| Outbox[Durable outbox] --> Chat[Private Telegram chat]
    Decide -->|Routine or ignore| Audit[(Decision history)]
    Store --> Runs[Completed research runs]
    Pilot[6 companies for ranking evaluation] --> Runs
    Runs --> MCP[Read-only MCP on VPS] --> Bot[Telegram follow-ups]
    Runs --> Digest[Daily summary · paused]
    Bot --> Chat
    Digest -.-> Chat
    Price[Historical prices] --> Replay[Offline evaluation]
    Runs --> Replay
    Leads[GDELT · 100 companies] --> Discovery[(Source discovery only)]
```

| Component | Job | Boundary |
| --- | --- | --- |
| [Collection](v2-data.md) | Preserve dated source evidence and corrections. Check issuer ownership against nine fixed feeds. | A headline match alone proves nothing about an issuer. |
| [Alerts](market-research/alerts.md) | Decide whether a new event warrants an interruption. | Independent of the six-company ranking pilot, price data and report schedule. |
| [Research pilot](v2-scoring.md) | Evaluate event materiality, company priority and industry breadth for six issuers. | The same completed runs still supply research reads. An absent score stays unknown. |
| [Search](v2-capture.md) | Combine text and optional vector results for research and theme review. | Similarity alone cannot establish ownership or change a score. |
| [MCP](v2-mcp.md) | Read completed results and check current source access. | No refresh, model call, message send or market quote. Keep access on the VPS until Tailscale. |
| [Telegram](v2-telegram.md) | Deliver urgent alerts, summarize daily changes when enabled and answer private follow-ups. | Replies use the saved evidence version. General chat and admin commands stay separate. |
| [Evaluation](v2-replay.md) | Compare prior rankings with later market outcomes. | Price sampling is opt-in. Replay cannot send alerts or tune live policy. |

## Fast market alerts

Group reports about **one event**, never the whole ticker or industry. Syndicated
copies would otherwise look like independent confirmation. A timestamp edit
does not justify another paid judgment. A substantive correction can.

Only an immediate decision can enter the outbox. With default delivery limits,
require confidence of at least 0.70 and evidence at most 30 minutes old from
one trusted primary source or two trusted publisher domains. Recheck access,
freshness, cooldown, quiet hours and the hourly cap before sending. The model's
`daily_report` label stays in the audit. The daily summary is selected separately
from completed research and omits inline citations. A reply retrieves them.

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

Daily delivery remains gated on verified company evidence, 20 trading days of baseline
data, a four-week ranking comparison and seven reviewed delivery cycles. Existing
alerts use their own [policy](market-research/alerts.md). Manual research, chat,
memory and shared tables remain supported independently.

## Deferred work

### Data sources and evidence access

- Use the 100-company discovery pool to identify missing direct feeds in a future
  review. Keep current matches as leads only. Validate ownership, timestamps,
  text quality and duplicates before adding a publisher.
- [Plan a public evidence search](v2-mcp.md#planned-evidence-search) over the latest
  eligible revisions. Keep exact references for replies and replay. Replacing
  scheduled snapshots remains open until history and report comparisons have
  an equivalent data source.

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
