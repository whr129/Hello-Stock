# Hello Stock · V1 to V2

24 December 2026 archive · Updated operating boundary on 30 December 2026 · [Test results](../reports/eval/v2-evaluation-20261224.md) · [Benchmark](v2-benchmark.md) · [Operations](ci-cd.md)

**Collection is live. Daily reports are paused. Scheduled V2 scoring and snapshot publication are retired.** The Telegram bot, scheduler, PostgreSQL and private research MCP service run on one VPS. The bot can explain stored evidence without generating a new analysis. Live alerts have a separate budget and delivery policy.

## How the system changed

~~~mermaid
flowchart LR
    subgraph Old["V1 · archived at 99a66f8"]
      A[Scheduled refresh] --> B[(Articles and signals)]
      B --> C[Daily attention report]
      B --> D[Chat research]
      B --> E[Alert policy and outbox]
    end
    subgraph New["V2 · original migration"]
      F[100 companies · headlines] --> G[Private leads]
      H[9 issuer feeds and 3 official macro feeds] --> I[Validate owner, URL and times]
      I --> J[(Observations and revisions)]
      J --> K{Eligible and funded?}
      K -->|Yes| L[Materiality assessment]
      K -->|No| M[Unassessed]
      L --> N[Freeze historical research run]
      M --> N
      N --> O[Read-only MCP on VPS]
      O --> P[Telegram evidence and replies]
      N -. paused .-> Q[Daily report]
      R[Fast collector] --> S[Alert assessment and policy]
      S --> T[Outbox and saved evidence]
      T --> P
    end
~~~

V1 calculated its scheduled report from refreshed signals. V2 stores what was known at each cutoff so a later correction can be shown without rewriting the original. The V1 daily publisher is retired. Manual research, chat, source management, memory, alert and ingestion services still use shared tables. Their migrations remain necessary for upgrades. See the [V1 archive](v1-archive.md).

| Merged steps | What changed | Boundary at that release |
| --- | --- | --- |
| #25–26 | Release controls and additive schema 0008 | V2 has its own roster, observations, events, assessments and completed runs |
| #27–28 | Capture revisions, check eligibility and reserve cost before scoring | Research Decisions off. Missing scores stay unknown |
| #29–30 | Private MCP reader and Telegram adapter | Five read tools. No public MCP port or Codex connection |
| #31–32 | Feedback, replay and schema 0009. Retired the V1 daily job | Feedback enabled. Daily delivery paused |
| #33–34 | Health checks, backup verification and deployment safeguards | Verify image digest, schema and persistent volume on promotion |
| #35–38 | US company evidence, free issuer feeds, bounded discovery and historical ranking sample | 100 discovery names, nine direct feeds, six historical test members |
| Evaluation release | Repair command dispatch, improve release excerpts and add evaluation tools | No new schema, credentials, paid schedule or delivery policy |

## Where the data goes

| Path | What it does | What the user can rely on |
| --- | --- | --- |
| Discovery | Every 15 minutes, match a public GDELT headline feed to 100 US companies locally | Leads stay private. They cannot trigger alerts, scores or publication |
| Direct evidence | Poll nine feeds every five minutes with alerts active and every 15 minutes otherwise. Validate the original host, issuer, publication and observation times. Retain corrections | All nine feed owners qualify independently for alert review. The Fed and two BLS feeds cover macro releases. SEC sources are disabled |
| Search and themes | PostgreSQL holds the text, aliases and optional pgvector embeddings. Lexical matching can find exact names. Vector similarity can suggest related passages when embeddings exist | A neighbor is a discovery hint. Direct company attribution still requires evidence. Theme discovery runs in observation mode pending review |
| Research | On-demand skills query the discovery MCP catalog at a fixed cutoff. Missing verified coverage can return separately labeled public press and pool leads | Earlier materiality scores and completed runs remain readable. No scheduled six-company scoring or publication continues |
| Alerts | A separate collector and classifier feed source, confidence, duplication and delivery checks. The outbox records delivery state | Alerts are on. Strict source review is required. Ambiguous sends require reconciliation. A missing report does not suppress alerts |
| Reads | The seven discovery tools serve current research. Five [archived tools](v2-mcp.md) preserve completed runs and exact historical references | Missing, stale and withdrawn evidence remain explicit. Reader tools cannot trigger writes, fetch articles or send messages |

## Telegram guide

| Task | Command or action |
| --- | --- |
| Start or inspect capabilities | `/help` and `/skills` |
| See changes in a completed run | `/changes`, then `/timeline` with up to three symbols from the archived run. Empty coverage is inconclusive |
| Inspect sources for an alert or report | Reply to the original saved message asking for the source or reason. Include a ticker for a multi-company message. Follow-ups use the saved revision when available |
| Inspect themes | `/themes` reports whether publishing is enabled. Candidates are private |
| Inspect inputs and jobs | `/sources`, `/sourcehealth`, `/runtime`, `/alerts` and `/refreshreport`. Runtime alerts are operational diagnostics |
| Inspect a failure | `/job` with its ID, `/trace` with a run ID, or `/step` with the run ID and step name |
| Manage memory | `/memory` lists saved entries. `/forget` needs a memory ID. Missing IDs cause no deletion |

V2 reads require the authorized private chat. The existing supervisor still handles general questions, web search and manual research. See [Telegram behavior](v2-telegram.md) for aliases and delivery flags.

## Project layout

| Location | Responsibility |
| --- | --- |
| [bot](../src/news_agent/bot/), [app](../src/news_agent/app/), [harness](../src/news_agent/harness/), [domains](../src/news_agent/domains/) | Telegram transport, supervisor, capability checks and command handlers |
| [scheduler](../src/news_agent/scheduler/), [ingestion](../src/news_agent/ingestion/), [alerts](../src/news_agent/alerts/) | Collection, refresh, classification, policy and delivery |
| [v2](../src/news_agent/v2/) | Roster, direct feeds, events, ranking, stored reads, MCP, Telegram replies, health and replay |
| [research](../src/news_agent/research/), [search](../src/news_agent/search/), [memory](../src/news_agent/memory/) | Manual analysis, web search and private user context |
| [storage](../src/news_agent/storage/), [migrations](../migrations/versions/) | Shared PostgreSQL data and schema history |
| [evaluation](../src/news_agent/evaluation/), [tests](../tests/), [reports](../reports/eval/) | Benchmarks, regression checks and measured results |

## Release and remaining gates

The original V2 migration verified an encrypted off-host copy at
`0009_alert_feedback`. Subsequent releases use the [current VPS-only backup
procedure](ci-cd.md#vps-only-backups). Verify the database volume, application
revisions, pending deliveries and feed health after restart.

Keep daily delivery paused. Resolve coverage gaps and review fresh independent
evaluation results, source attribution, cost and delivery behavior. The fixed
session trial is retired. New discovery spending and sends retain their separate
authorization. Set up Tailscale before testing remote Codex access. The
[ongoing evaluation plan](discovery-evaluation.md) defines the retained checks.
