# Hello Stock

Hello Stock is a Telegram assistant for market research. It ranks companies and themes
by the attention they receive, shows the evidence behind each signal, and flags gaps
in the data. It also answers general web questions and can deliver daily research and
time-sensitive alerts. Its reports are informational and do not recommend trades.

**[Architecture walkthrough](reports/hello-stock-architecture.html)** ·
[V2 design](reports/hello-stock-option-b-plan.html) ·
[V1 archive and migration](docs/v1-archive.md) ·
[System design](docs/architecture.md) · [Telegram commands](#telegram-commands) ·
[Deployment](docs/ci-cd.md)

## Try it in Telegram

| I want to… | Send | What happens |
| --- | --- | --- |
| Populate a new database | `/refresh all` | Fetch sources and market data, then build research signals. |
| See the latest rankings | `/candidates` | Read stored candidates that pass the evidence checks. |
| Update analysis | `/research` | Recompute signals from stored content before ranking candidates. |
| Investigate one company | `/signals NVDA` | Explain the ticker’s score, movement, links, and missing evidence. |
| Diagnose an empty report | `/refreshreport`, then `/sourcehealth` | Check the last fetch, failures, and source quality. |

A refresh can succeed with no qualifying candidates. Check the source coverage and
[evidence rules](docs/market-research/evidence-grounding.md) before changing thresholds.
Ask a question in plain language for general web search or a guided investigation.
Use explicit commands for changes to sources and memory.

## Architecture

Two Python processes share PostgreSQL with pgvector. Each owns a connection pool.
The bot handles interactive requests. The scheduler refreshes data, consolidates
memory, and delivers reports. Optional market alerts run alongside the refresh loop.

```mermaid
flowchart LR
    User[Telegram] --> Bot[Bot supervisor]
    Bot -->|Command| Domain[Domain handlers]
    Bot -->|Question| Main[Main agent]
    Main --> Tools[Permitted tools]
    Tools --> Domain
    Domain <--> DB[(PostgreSQL + pgvector)]
    Sources[Feeds and market data] --> Refresh[Scheduler refresh]
    Refresh --> DB
    DB --> Reports[Daily report and optional alerts]
    Reports --> User
    Bot -->|Checked reply| User
```

Open [the HTML walkthrough](reports/hello-stock-architecture.html) in a browser from
your checkout to trace individual requests and background jobs. On GitHub, download
the HTML file to view it. The page works offline. Its source links use the checkout.

For the design rationale, open the [nine design chapters](reports/hello-stock-option-b-plan.html#directory)
or go straight to the [v1 to v2 migration checklist](reports/hello-stock-migration.html).
Keep the HTML files and `hello-stock-design.css` together in `reports/` for offline review.

## V2 rollout

Merging to `main` publishes a container. [Production promotion](docs/ci-cd.md)
is manual. V1 remains the default. V2 operates on the same PostgreSQL instance,
and each user-facing feature starts disabled.

| Stage | Code and operating instructions |
| --- | --- |
| Prepare the roster | [Apply 0008 and preview a reviewed USD universe](docs/v2-data.md). Validate membership and issuer aliases before activation. |
| Collect changes | [Enable capture, then backfill in batches](docs/v2-capture.md). Discovery candidates stay private. |
| Assess and rank | [Configure the trusted feeds and a separate spending limit](docs/v2-scoring.md). Inspect coverage and [replay recorded data](docs/v2-replay.md). |
| Share evidence | [Provision the restricted MCP reader and SSH tunnel](docs/v2-mcp.md). A Mac connection is optional for Telegram. |
| Deliver reports | [Configure a private destination and verify message replies](docs/v2-telegram.md). Test ambiguous sends before cutover. |
| Collect ratings | [Apply 0009 and enable private feedback](docs/v2-feedback.md). Compare the pilot without changing live policy. |

A fresh installation uses `alembic upgrade head` for both additive migrations.
Do not import a synthetic roster into production. The repository contains no live
coverage claims, released historical results or automatically approved topics.

## Local setup

Use Python 3.11 or newer and a PostgreSQL database with pgvector available.
From the repository root, create an environment and install the development tools.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
test -f .env || cp .env.example .env
```

Edit `.env` and keep it private. The bot needs `TELEGRAM_BOT_TOKEN`. Set
`OPENAI_API_KEY` for model-backed chat, embeddings, and web search. Provider calls
can incur charges. Set `DATABASE_URL` to a database the host can reach. For example,
a development database listening on port 5433 could use the following URL.

```dotenv
DATABASE_URL=postgresql+asyncpg://news_agent:news_agent@localhost:5433/news_agent
```

The [deployment Compose stack](docs/ci-cd.md) keeps PostgreSQL on an internal network.
It does not expose that port to the host. For a local trial, set
`DAILY_RESEARCH_REPORT_ENABLED=false` and leave `MARKET_ALERTS_ENABLED=false`
until you have chosen a destination.

```bash
alembic upgrade head
news-agent-harness inspect
```

Start `news-agent` in one activated terminal and `news-agent-scheduler` in another.
Send `/skills` to the bot, then `/refresh all`. To inspect the stored report without
sending a Telegram message, run `news-agent-harness research.report --text`.
This command can check links over the network and save their status.

## Telegram commands

| Area | Commands |
| --- | --- |
| Research | `/research`, `/candidates`, `/signals <ticker>`, `/researchstatus`, `/sourcehealth` |
| Sources | `/sources`, `/addsource <provider> <target>`, `/sourceconfig <id> <key> <value>`, `/sourcefields <id> <field> <value>`, `/sourcetest <id>`, `/sourcepack [category]`, `/removesource <id>` |
| Refresh | `/refresh [market_prices\|breaking_resources\|daily_resources\|all]` |
| Runtime | `/runtime`, `/job <run-id>`, `/refreshreport [run-id]`, `/trace <run-id>`, `/step <run-id> <step-name>`, `/alerts` |
| Memory | `/memory`, `/forget <memory-id>`, `/resetmemory` |
| Help | `/start`, `/help`, `/skills`, `/resources` |

## Daily research report

The scheduler defaults to **18:00 America/Toronto**. Set a fixed destination before
using it in a shared installation. A zero chat ID selects the most recent user chat
when that day’s report starts. The bot needs access to the chosen chat.

```dotenv
DAILY_RESEARCH_REPORT_ENABLED=true
DAILY_RESEARCH_REPORT_TIME=18:00
DAILY_RESEARCH_REPORT_TIMEZONE=America/Toronto
DAILY_RESEARCH_REPORT_CHAT_ID=0
DAILY_RESEARCH_REPORT_MAX_CANDIDATES=3
```

Use a 24-hour `HH:MM` time and an IANA time zone. Restart the scheduler after changes.
The first eligible tick sends the report after
due refreshes and memory jobs finish. See [delivery and retries](docs/architecture.md#daily-research-report)
for local dates, restarts, and chunk checkpoints. `/refreshreport` shows diagnostics on demand.

## Market news and sentiment alerts

Market alerts start **disabled**. Shadow mode records decisions and can spend money
without sending immediate alerts. Jev via OpenRouter is the default decision provider.
OpenAI Decisions is an explicit alternative. Neither provider automatically replaces the other.

Read the [alert runbook](docs/market-research/alerts.md) for setup, budgets, destination
selection, and recovery. `/alerts` shows operational alerts and, when enabled, market
alert activity. `RUNTIME_ALERT_TELEGRAM_CHAT_ID` controls separate operator notifications.

## Development and evaluation

```bash
PYTHONPATH=src .venv/bin/pytest -q
PYTHONPATH=src .venv/bin/ruff check .
```

The [test guide](tests/README.md) explains offline checks and the disposable
PostgreSQL suite. CI exercises migrations, concurrent claims, and delivery recovery
on a dedicated database. Never point those tests at application data.

[Live evaluation](docs/market-research/evaluation.md) uses a migrated, populated,
isolated database. It can call paid APIs and write conversation and runtime data.

```bash
news-agent-eval --cases tests/evaluation/market_research_cases.jsonl
```

## Documentation

- [Architecture and design decisions](docs/architecture.md) and [interactive review](reports/hello-stock-architecture.html)
- [Harness profiles, CLI, and remote tools](docs/harness.md)
- [Research behavior and source setup](docs/market-research/index.md) and [evidence rules](docs/market-research/evidence-grounding.md)
- [Market alerts](docs/market-research/alerts.md) and [CI/CD and deployment](docs/ci-cd.md)
- [Contributor instructions](AGENTS.md) and [tests](tests/README.md)
