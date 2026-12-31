# Hello Stock

A private Telegram research assistant backed by PostgreSQL and pgvector. The
scheduler collects dated market evidence. Telegram requests research on demand
through a VPS-local MCP service. Research is informational.

**[Telegram owner guide and chat checks](docs/telegram-upgrade.md)** · [Local handoff](docs/local-handoff.md) · [December 29 controls](reports/eval/discovery-controls-20261229.md)
· [Issuer capture](docs/discovery-engineering.md#issuer-capture-runtime)
· [Writer handoff](docs/discovery-migration.md#r3-database-writer-fence)

**[Offline discovery results](reports/eval/discovery-verification-20261228.md)** · [Architecture and rollout](docs/discovery-engineering.md) ·
[Seven MCP tools](docs/discovery-mcp.md) · [Dynamic report skills](docs/discovery-interfaces.md) ·
[Migration checklist](docs/discovery-migration.md). Historical V2 replies
retain their original research runs.

[Discovery evaluation framework](docs/discovery-evaluation.md) ·
[Theme outcomes and Telegram reviews](docs/discovery-monitoring.md) ·
[Run the offline benchmark](tests/evaluation/discovery/README.md)

**[V2 architecture and decisions](reports/hello-stock-architecture.html)** ·
[User guide](reports/hello-stock-architecture.html#alerts) ·
[Migration report](docs/v2-migration-report.md) ·
[Evaluation results](reports/eval/v2-evaluation-20261224.md) ·
[Data infrastructure and operating costs](reports/eval/data-infrastructure-20261225.md) ·
[Story deduplication and storage](reports/eval/dedup-retention-20261225.md) ·
[Benchmark](docs/v2-benchmark.md) ·
[Tradeoffs](reports/eval/v2-tradeoffs-20261224.md) ·
[Operations](docs/ci-cd.md) · [V1 archive](docs/v1-archive.md)

## V2 deployment

The [company registry](docs/v2-data.md#company-registry) connects headline matching,
event attribution and private Telegram lookup. Use `/registry`, `/registry NVDA`
or `/registry HBM`. Migration `0023` keeps existing lists. On a fresh install
the bot or capture scheduler loads the bundled 100 companies at startup.

The [20 official feeds](docs/v2-data.md#direct-issuer-collection) cover 20 of the
100 companies. The original nine retain alert review. The other 11 collect evidence only.
The 100-company discovery pool supplies
unverified links on request. [Compare B, B2 and headline-aware C before and after company filtering](reports/eval/discovery-attribution-20261230.md).

On-demand research uses the discovery MCP tools. Verified ranking requires
enrolled evidence. The scheduler no longer creates V2 ranking snapshots.
Migration `0022` retires the old focused roster and preserves saved replies.
Keep paid research and new deliveries off pending separate approval.
Use `python -m news_agent.v2.health` to check collection health.

| Stage | Code and operating instructions |
| --- | --- |
| Prepare coverage | [Review issuer sources](docs/issuer-readiness.md) before enabling verified capture. |
| Collect changes | [Enable capture, then backfill in batches](docs/v2-capture.md). Discovery candidates stay private. |
| Collect headlines | [Use the built-in company list](docs/v2-data.md#headline-collection). Matching runs locally without model calls or alerts. |
| Inspect company events | [Read official releases and selected articles](docs/v2-capture.md#selective-article-reading) after migration `0025`. Private extraction and model checks default to off. [Evaluation](reports/eval/reading-pipeline-20261231.md) |
| Poll issuer news | [Preview or enable direct feeds](docs/v2-data.md#direct-issuer-collection). Each can cover only its own company. |
| Assess and rank | [Compare rankings against fixed evidence](docs/discovery-evaluation.md). Inspect coverage and [replay recorded data](docs/v2-replay.md). |
| Share evidence | [Provision the VPS-local MCP reader](docs/v2-mcp.md). Set up Tailscale before testing Codex access. |
| Deliver reports | [Configure a private destination and verify message replies](docs/v2-telegram.md). Test ambiguous sends before cutover. |
| Collect ratings | [Enable private feedback](docs/v2-feedback.md). Compare policies offline. |

A fresh installation uses `alembic upgrade head`. Keep synthetic evaluation
fixtures outside production.

## Local setup

Use Python 3.12 to match CI and Docker, and PostgreSQL with pgvector available.
From the repository root, create an environment and install the development tools.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
test -f .env || cp .env.example .env
```

Edit `.env` and keep it private. Set `TELEGRAM_BOT_TOKEN` and the positive
`TELEGRAM_OWNER_USER_ID` of the one private operator. Use that same ID for any
enabled daily report, market alert or runtime notification destination. A conflicting
destination is blocked. The owner ID alone never enables delivery. Zero disables
general chat, memory, runtime and source administration. See the
[single-user access rules](docs/v2-telegram.md) for existing installs. Put API keys in environment
variables and keep them out of chat. Set
`OPENAI_API_KEY` for model-backed chat, embeddings, and web search. Provider calls
can incur charges. Set `DATABASE_URL` to a database the host can reach.

For upgrades, read the [migration and rollback limits](docs/ci-cd.md#failure-and-application-only-rollback)
before upgrading through `0010_source_articles` and `0011_schema_integrity`.
Use PostgreSQL 15 or newer with pgvector.

The [deployment Compose stack](docs/ci-cd.md) keeps PostgreSQL on an internal network.
It does not expose that port to the host. For a local trial, set
`DAILY_RESEARCH_REPORT_ENABLED=false` and leave `MARKET_ALERTS_ENABLED=false`
until you have chosen a destination.

```bash
alembic upgrade head
alembic check
news-agent-harness inspect
```

Start `news-agent` in one activated terminal and `news-agent-scheduler` in another.
Send `/skills` to the bot, then `/refresh all`. To inspect the stored report without
sending a Telegram message, run `news-agent-harness research.report --text`.
This command can check links over the network and save their status.

## Telegram commands

| Area | Commands |
| --- | --- |
| [Owner research skills](docs/telegram-upgrade.md) | `/status`, `/discovery`, `/leads [ticker]`, `/evidence <topic>`, `/research`, `/weekly`, `/company <ticker>`, `/themes`, `/theme <name>` |
| V2 research | `/changes`, `/timeline <ticker>` |
| Compatibility and source health | `/candidates`, `/signals <ticker>`, `/researchstatus`, `/sourcehealth` |
| Sources | `/sources`, `/addsource <provider> <target>`, `/sourceconfig <id> <key> <value>`, `/sourcefields <id> <field> <value>`, `/sourcetest <id>`, `/sourcepack [category]`, `/removesource <id>` |
| Refresh | `/refresh [market_prices\|breaking_resources\|daily_resources\|all]` |
| Runtime | `/runtime`, `/job <run-id>`, `/refreshreport [run-id]`, `/trace <run-id>`, `/step <run-id> <step-name>`, `/alerts` |
| Memory | `/memory`, `/forget <memory-id>`, `/resetmemory` |
| Help | `/start`, `/help`, `/skills`, `/resources` |

`/refresh all` refreshes research without requesting market prices. For evaluation,
use `/refresh prices` or set a positive `MARKET_PRICE_PIPELINE_INTERVAL_SECONDS`
for market-hours sampling. Zero disables sampling. MCP and alerts need no prices.

## Daily research report

Delivery defaults off. The schedule defaults to 18:00 America/Toronto. Configure a positive private
`DAILY_RESEARCH_REPORT_CHAT_ID` before enabling delivery. The renderer switch
`V2_REPORTS_ENABLED` is independent of `DAILY_RESEARCH_REPORT_ENABLED`.
Keep the latter off during evaluation. The V2 summary omits inline citations.
Reply to the message with “source” and the ticker to see its original evidence.
See [delivery rules](docs/v2-telegram.md).

## Market news and sentiment alerts

Market alerts start **disabled**. Shadow mode records decisions and can spend money
without sending immediate alerts. Jev via OpenRouter is the default decision provider.
OpenAI Decisions is an explicit alternative. Neither provider automatically replaces the other.
On upgrade, set `MARKET_ALERT_STRICT_SOURCES=true` explicitly if an older
environment overrides the default. Only immediate decisions can send an alert.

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

- [Discovery engineering plan](docs/discovery-engineering.md) · [Current gaps](docs/discovery-gap-review.md) · [Upgrade checklist](docs/discovery-migration.md) · [Release tests](docs/discovery-verification.md)
- [Investment discovery product plan](docs/opportunity-discovery.md) · [P0](docs/discovery-p0.md) · [P1](docs/discovery-p1.md) · [Codex and MCP](docs/discovery-mcp.md) · [Evaluation](docs/discovery-evaluation.md)
- [Architecture and design decisions](docs/architecture.md) and [interactive review](reports/hello-stock-architecture.html)
- [Harness profiles, CLI, and remote tools](docs/harness.md)
- [Research behavior and source setup](docs/market-research/index.md) and [evidence rules](docs/market-research/evidence-grounding.md)
- [Market alerts](docs/market-research/alerts.md) and [CI/CD and deployment](docs/ci-cd.md)
- [Contributor instructions](AGENTS.md) and [tests](tests/README.md)
