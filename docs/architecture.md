# Architecture and operations

[Open the visual walkthrough](../reports/hello-stock-architecture.html) ·
[Run locally](../README.md#local-setup) · [Harness configuration](harness.md) ·
[Alert operations](market-research/alerts.md)

The default service still runs the v1 paths below. The [v2 diagrams](../reports/hello-stock-option-b-plan.html)
and [migration checklist](../reports/hello-stock-migration.html) describe the broader target.
See [CI/CD](ci-cd.md) for manual promotion and [rollout steps](../README.md#v2-rollout)
for the implemented controls.

## Optional v2 flow

1. Bulk and urgent collection append [dated observations](v2-capture.md) alongside
   existing articles. Direct links use the [activated roster](v2-data.md).
   Text search works even when compatible vectors are missing.
2. With capture enabled, the scheduler runs a bounded [research batch](v2-scoring.md)
   every 15 minutes and publishes an immutable view. Paid decisions require an
   explicit flag and a positive budget. Optional hourly discovery records private
   candidates independently of delivery. The v1 alert policy has its own source gate.
3. The [MCP service](v2-mcp.md), CLI and [Telegram bot](v2-telegram.md) use the
   same completed runs. Telegram can query the VPS locally during a read-service outage.
   Confirmed report chunks point to their original run and revisions.
4. [Private ratings](v2-feedback.md) reference confirmed deliveries only. The
   [offline evaluator](v2-replay.md) has no path to production settings or sends.

The daily report compares available completed views. Incomplete coverage,
unverified links, unsupported filing metadata and missing historical windows stay
visible as gaps. Human theme review, real-data evaluation and release decisions
remain separate from scheduled processing.

Hello Stock runs a Telegram bot and a scheduler. They share PostgreSQL and the same
Python domain code. LangGraph coordinates chat and refresh in separate graphs.
Each process owns its own SQLAlchemy connection pool. A manual
`/refresh` invokes the refresh graph from the bot process. It does not send a job
to a separate scheduler service.

## Processes and storage

| Owner | Entry point | Work |
| --- | --- | --- |
| Telegram bot | [main.py](../src/news_agent/main.py) | Poll Telegram, invoke the chat graph, send replies |
| Scheduler | [scheduler/jobs.py](../src/news_agent/scheduler/jobs.py) | Run bulk refresh, memory jobs, daily delivery, cleanup, and optional alert tasks |
| Operator CLI | [harness/cli.py](../src/news_agent/harness/cli.py) and [alerts/cli.py](../src/news_agent/alerts/cli.py) | Inspect or run a single operation using the selected profile |
| PostgreSQL with pgvector | [Application models](../src/news_agent/storage/models.py) and [alert tables](../src/news_agent/alerts/storage.py) | Persist evidence, vectors, chat state, jobs, traces, budgets, and pending deliveries |

The scheduler creates its [session factory](../src/news_agent/storage/database.py)
once and passes it to every tick, report, and alert task. Jobs open separate sessions.
The process disposes its engine at shutdown. Reuse the factory when adding a periodic
task. Creating an engine per tick would multiply connection pools.

Schema changes belong in [Alembic migrations](../migrations/versions/). Application
data survives process restarts. An empty database loses delivery checkpoints, user
memory, and historical evidence even if the applications start successfully.

## Chat flow

The [Telegram handler](../src/news_agent/bot/handlers.py) passes the user ID, chat ID,
and text into the [supervisor](../src/news_agent/app/supervisor.py). One harness scope
spans the graph, including any reflection retry.

| Stage | What happens |
| --- | --- |
| Load | With interactive memory enabled, load the chat window and retrieve relevant memories scoped to the user. Fall back to recent memories when semantic search returns none. |
| Route | The [router](../src/news_agent/agent/router.py) supplies the command catalog for Telegram and classifies input. Known commands invoke a domain handler. Free text and unknown commands go to the main agent. |
| Execute | The harness resolves allowed capabilities, validates arguments, and records results. The model can request work through exposed tools. |
| Review | Apply financial guardrails to research and main-agent replies. Optional reflection can accept the reply, request a corrected route, or report failure. One retry is allowed by default. Failure or exhaustion leaves an explicit note. |
| Persist | With memory enabled, save conversation events and the rolling session, then enqueue eligible consolidation work. The handler splits the resulting reply into Telegram messages. |

### Two ways to ask about NVDA

- **`/signals NVDA`** goes to `command.research`. The handler retrieves ticker
  history, checks the evidence links, saves updated link status, and formats a signal
  explanation. A missing symbol returns usage. An empty history returns an explicit gap.
- **“What changed for Nvidia?”** goes to [MainAgent](../src/news_agent/agent/main_agent.py).
  If it selects `research_agent`, the [adapter](../src/news_agent/agent/tools.py)
  uses `/signals` for one ticker and `/research` otherwise. The tool result returns
  to the model with the original call ID. Without a usable model response, the agent
  can use deterministic routing through the same executor.

### Who decides what runs?

The supervisor owns control flow. The [harness](../src/news_agent/harness/service.py)
builds the registry and resolves profiles. The [executor](../src/news_agent/harness/executor.py)
applies permissions, input validation, execution order, deadlines, and budgets.
Independent reads can overlap. Writes impose an ordering boundary. Child agents share
their parent’s limits and cannot expand the caller’s permissions.

| Component | Responsibility |
| --- | --- |
| [ResearchSubagent](../src/news_agent/research/agents.py) | Plan the request, retrieve or recompute signals, validate evidence, and optionally enrich the report |
| [NewsSubagent](../src/news_agent/domains/news/subagent.py) | Manage sources, memory commands, refreshes, resources, and help |
| [RuntimeSubagent](../src/news_agent/domains/runtime/subagent.py) | Read runs, traces, errors, refresh reports, and alert history |
| [GeneralSearchService](../src/news_agent/search/service.py) | Answer general web questions with sources returned by the provider |

The [research planner](../src/news_agent/research/planner.py) is deterministic.
Its role names describe a plan recorded in traces. Extra model delegates require
explicit harness configuration. See [profiles, remote MCP, and OAuth](harness.md).

## Refresh and memory flow

The [bulk tick](../src/news_agent/scheduler/service.py) runs due pipelines sequentially
when a refresh can start. It then processes memory jobs, checks daily delivery, and
performs retention cleanup. The loop sleeps for `SCHEDULER_TICK_SECONDS` (60 by
default) **after** the tick finishes. A slow refresh can delay later work.

| Pipeline | Default interval | Eligible work |
| --- | --- | --- |
| `market_prices` | 10 minutes | Market snapshots during US trading hours |
| `breaking_resources` | 30 minutes | Due breaking-tier feeds |
| `daily_resources` | 24 hours | Due daily-tier feeds |

The [refresh graph](../src/news_agent/graph/scheduler_graph.py) orders the
[ingestion steps](../src/news_agent/graph/nodes.py). Source and ticker fetches run in
parallel with bounded retries. A failed fetch is recorded while other sources continue.
The graph filters for market relevance, normalizes and deduplicates articles, stores
embeddings and summaries, extracts mentions, enriches sector context, backfills
evidence links, scores signals, counts confident signals, and prunes old data.

**Ranking and publication are separate decisions.** The [scorer](../src/news_agent/research/scoring.py)
computes attention scores. [Evidence analysis](../src/news_agent/research/analysis.py)
checks source independence and trust. [Link validation](../src/news_agent/research/link_validation.py)
can downgrade the result. Strong evidence is the default threshold for candidate lists.
A ticker lookup can still explain a weak signal. See [evidence grounding](market-research/evidence-grounding.md).

| Request | Source of the result |
| --- | --- |
| `/refresh all` | Fetch and process new data using the refresh graph |
| `/research` | Recompute analysis from stored content before retrieving candidates |
| `/candidates` | Retrieve ranked snapshots without running the scoring pipeline |
| `/signals <ticker>` | Read the selected ticker’s history and explain score movement |
| `research.report` | Build the daily report from recently updated 24-hour signals |

`RESEARCH_WEB_ENABLED` defaults to false. When enabled, company research may supplement
stored evidence without changing the stored score. General web search is separately available.

The [chat window](../src/news_agent/memory/short_term.py) defaults to 20 messages per chat
and expires after 30 days. By default, 20 new user messages make a [consolidation job](../src/news_agent/memory/consolidation.py)
eligible. The job extracts durable facts, compares existing memories for that user,
and adds, updates, or skips candidates. Scheduled and CLI profiles disable conversation
memory by default.

## Daily research report

The [daily delivery service](../src/news_agent/scheduler/reports.py) checks the configured
local date and time on each bulk tick. The default is 18:00 in `America/Toronto`. A
missing token or destination skips delivery. A zero destination selects the latest
user chat when a new report starts. The scheduler retains that destination across retries.

A transaction-scoped PostgreSQL advisory lock prevents simultaneous delivery by two
schedulers. The local date identifies the run in `runtime_runs`. The scheduled profile
calls [research.report](../src/news_agent/research/service.py) with an explicit reference
time. It selects 24-hour signals updated within the preceding day, validates links,
filters eligible candidates, and adds available alert context when enabled.
It does not load a user’s conversation or replay missed days.

The default retry policy allows three attempts at least 300 seconds apart
(`DAILY_RESEARCH_REPORT_MAX_ATTEMPTS` and `DAILY_RESEARCH_REPORT_RETRY_SECONDS`).
Each sent chunk has a database checkpoint. Normal retries resume at the next chunk.
A crash after Telegram accepts a chunk but before the checkpoint can duplicate that chunk.

## Fast market alerts

When enabled, three independent tasks run alongside the bulk loop. They share the
scheduler’s pool and coordinate through durable records.

1. **Collect.** The [collector](../src/news_agent/alerts/collector.py) claims eligible
   global sources, commits the lease, then fetches them. Alert polling uses separate
   timestamps. Bulk ingestion later handles embeddings and summaries.
2. **Assess.** The [service](../src/news_agent/alerts/service.py) groups revisions and
   sentiment evidence. It checks freshness, input size, permission, credentials, and
   budget before calling the selected decision provider. The alert executor owns
   `alerts.assess`. Ordinary chat tools cannot invoke that paid operation directly.
3. **Deliver.** A decision can request `immediate_alert`, `daily_report`, or `ignore`.
   Host [policy](../src/news_agent/alerts/policy.py) checks eligibility. A completed
   decision and any delivery request commit together. The [dispatcher](../src/news_agent/alerts/delivery.py)
   claims queued work, rechecks eligibility, sends chunks, and records progress.

The outbox and budget records survive trace cleanup. Known failures can retry.
If Telegram acceptance is uncertain, delivery becomes `unknown` and automatic replay
stops. This differs from the daily report’s checkpoint behavior. See the
[alert runbook](market-research/alerts.md) for provider selection and recovery.

## Runtime visibility

| Symptom | First check | Follow-up |
| --- | --- | --- |
| Empty candidate list | `/refreshreport` | Check `/sourcehealth` and `/signals <ticker>` for evidence gaps. |
| Unexpected answer | `/trace <run-id>` | Inspect `/step <run-id> <step-name>` for routing, failures, and retries. |
| Missing daily report | `/runtime` and `/job <run-id>` | Check local date, destination, refresh duration, and chunk progress. |
| Missing market alert | `/alerts` and `news-agent-alerts inspect` | Check the decision, shadow mode, delivery policy, and queue state. |

[Runtime tracing](../src/news_agent/observability/runtime.py) records runs, ordered steps,
and errors. Refresh diagnostics stay in run metadata. `RUNTIME_ALERT_TELEGRAM_CHAT_ID`
controls separate operator notifications about failures. A deterministic fallback
can still return a reply when a provider is unavailable. Check the trace and
evaluation metadata to confirm whether a live request succeeded.

## Configuration

[Settings](../src/news_agent/settings.py) defines defaults. [.env.example](../.env.example)
lists common overrides. The [harness guide](harness.md) covers profile precedence,
model limits, and tool access. Keep credentials in the process environment or a private
`.env` file. Use [CI/CD and deployment](ci-cd.md) for container and rollback procedures.

| To change | Start with |
| --- | --- |
| Model choice and tool limits | `OPENAI_MODEL`, `MAIN_AGENT_MODEL`, `MAIN_AGENT_MAX_TOOL_ITERATIONS` |
| Web search and answer review | `GENERAL_SEARCH_*`, `RESEARCH_WEB_*`, `ANSWER_REFLECTION_*` |
| Feed coverage | `DEFAULT_SOURCE_PACK_ENABLED`, `DEFAULT_SOURCES_JSON`, [per-source settings](market-research/index.md#sources) |
| Ranking and eligibility | `SIGNAL_WEIGHT_*`, `SOURCE_HEALTH_MIN_SCORE`, [evidence rules](market-research/evidence-grounding.md) |

## Maintenance

| Command | Effect |
| --- | --- |
| `news-agent-validate-sources` | Probe the source pack over the network. Writes require `--write`. |
| `news-agent-backfill-evidence --limit 500` | Update recoverable evidence links in historical snapshots. |
| `news-agent-reset-data --scope generated` | Truncate generated research and runtime tables, preserving users, sources, and memory. |
| `news-agent-reset-data --scope all` | Truncate all application tables while retaining the schema. |

**Both reset commands delete rows.** Verify the target database and back up required
data first. The [test guide](../tests/README.md) explains the disposable database
required for transaction and migration tests.

## Maintaining the architecture review

Update this document and the [standalone walkthrough](../reports/hello-stock-architecture.html)
in the same change when routing, data ownership, scheduling, or delivery behavior changes.
Edit the matching flow in the HTML file directly. Its diagrams, styles, and controls
are inline. Use relative paths to source files so links follow the checked-out branch.
Open the file locally, try each flow and its links, then check the narrow layout and
print preview. Keep deployment-specific results in dated evaluation reports.

Maintain the [v2 chapter directory](../reports/hello-stock-option-b-plan.html#directory)
and edit each topic in its linked HTML file. The chapters share
[one stylesheet](../reports/hello-stock-design.css) and need no build step.
Keep schema definitions in chapter 02, release criteria in 07, deferred work in 08
and the deployment sequence in 09. Preserve links to moved sections for existing bookmarks.

The [harness proposal](stock-news-harness-proposal.md) and
[migration plan](market-intelligence-migration-plan.md) preserve the original design
discussions. Use this page for implemented behavior.
