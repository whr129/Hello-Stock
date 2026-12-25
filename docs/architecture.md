# Hello Stock architecture

[Migration and operating status](v2-migration-report.md) · [Evaluation protocol](v2-benchmark.md)

[Offline technical guide](../reports/hello-stock-architecture.html) · [Deployment](ci-cd.md) · [V1 archive](v1-archive.md)

## How an event reaches a report

[Scoring](../src/news_agent/v2/scoring.py) constructs one set of qualifying
observations for the paid request and the frozen projection. [Ranking](../src/news_agent/v2/ranking.py)
orders company events independently of labels or prices. Publication saves the
result and its evidence. Telegram uses the same display limits as the
[offline audit](v2-replay.md#prospective-audit). The audit reads stored inputs
and joins reviewer judgments after selection. A missing score stays unknown.

## Ownership

```mermaid
flowchart TD
    Headlines[GDELT headlines] --> Match[Match 100 companies locally]
    Match --> Leads[(PostgreSQL · discovery only)]
    Feeds[Public sources] --> Scheduler[Scheduled collection]
    Issuers[Direct issuer feeds] --> Verify[Check original release, time and owner]
    Scheduler --> DB[(PostgreSQL and pgvector)]
    Verify --> DB
    DB --> Gate{Approved event and budget?}
    Gate -->|Yes| Score[OpenAI Decisions]
    Score --> DB
    Gate -->|No| Unscored[Keep unassessed]
    Unscored --> DB
    Roster[Six test companies with dated evidence] --> Views[Completed snapshots]
    DB --> Views
    Views --> MCP[Read-only MCP]
    MCP --> Bot[Telegram bot]
    Views --> Daily[Daily report]
    Fast[Fast news collector] --> Alerts[Alert policy and outbox]
    Daily --> Chat[Private Telegram chat]
    Alerts --> Chat
    Chat --> Bot
    Bot --> Chat
```

The six test companies and all nine direct feed owners are part of the 100-company
list. A headline match ends at storage. Only dated, attributable evidence enters
company research. Alerts have separate sources and spending rules.

| Owner | Responsibility | Boundary |
| --- | --- | --- |
| [Scheduler](../src/news_agent/scheduler/jobs.py) | Collect, store and evaluate changes. Run alerts on independent intervals. | Research reads cannot trigger paid work. |
| [Data](v2-data.md) | Dated US issuer membership and immutable evidence revisions | Membership at capture controls attribution. |
| [Search](v2-capture.md) | Lexical and vector retrieval, candidate discovery and reviewed exposure | Similarity alone cannot change a score. |
| [Publication](v2-scoring.md) | Freeze one result per cutoff and version | Missing coverage limits comparison. |
| [MCP](v2-mcp.md) | Read public results and check current access | VPS loopback only. Tailscale precedes any Codex test. |
| [Bot](v2-telegram.md) | Authorize private requests and resolve replies to original evidence | Administrative commands, memory and general chat keep separate routes. |
| [Evaluation](v2-replay.md) | Replay recorded knowledge and compare outcomes | No live sends, costs or policy changes during replay. |

## Release checks

Use `python -m news_agent.v2.health` inside the application environment. The command
reads aggregate state only. Inspect feed gaps, unassessed events, budget reservations,
failed jobs and unresolved delivery before changing feature switches.

Daily delivery remains gated on verified company evidence, 20 trading days of baseline
data, a four-week ranking comparison and seven reviewed delivery cycles. Existing
alerts use their own [policy](market-research/alerts.md). Manual research, chat,
memory and shared tables remain supported independently.

## Deferred work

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
