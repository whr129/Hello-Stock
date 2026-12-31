# Hello Stock

A personal market research notebook for Telegram and Codex. Ask **what changed
in my feeds over the last day?** Get up to three dated links, a possible
connection between them and a question to check next. Reply to reopen the
source behind a specific item.

**Final release · active development has ended.** In a small paired evaluation,
ordinary Codex with web search and Codex with collected evidence each found a
new development on **11 of 20** questions. A separate replay found no confirmed
earlier or exclusive discovery from saved history. That left a useful, smaller
job for this project — collect once, show the evidence and let the reader judge.

[Experiments and retirement](docs/experiments-and-retirement.md) ·
[Architecture](docs/architecture.md) · [Tests](tests/README.md)

## Try it offline

Use Python 3.12 from the repository root. After installation the demo needs no
network, model key, bot token or database.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
python -m news_agent.digest --demo
python -m pytest -q tests/unit/test_digest.py
```

**Fictional example, March 20, 2026** · Five observations become four story
groups after one copy is folded. Three headlines share a phrase.

> **Battery storage** · A port approved a lease, Hill delayed a project until
> October and Bay connected a site to the grid. A delay can shift the rollout.
> Which projects still have a firm date?

The actual report shows each headline with its own publication time, first
observation of that revision, version and link. The demo uses reserved
`.example` addresses. The question is exploratory. Three sites can repeat one
announcement. The report establishes neither an independent event count nor a
validated ranking, prediction or investment recommendation.

## Run a private bot

For a **fresh installation**, use Docker Compose with PostgreSQL 16 and pgvector.
Review the [bundled sources](docs/market-research/default-sources.json) and
their terms before collection. Keep the environment file private.

1. Run `test -f .env || cp .env.example .env`. Set `TELEGRAM_BOT_TOKEN`,
   `TELEGRAM_OWNER_USER_ID` (your positive numeric user ID) and a strong,
   random alphanumeric `POSTGRES_PASSWORD`.
2. Set `CHANGE_CAPTURE_ENABLED=true` and `V2_REPORTS_ENABLED=true`. Together
   these select the existing scheduled capture path and skip legacy scheduled
   analysis. Leave model keys blank and delivery switches off. This setup
   collects in the background and sends a digest only when asked.
3. Run `docker compose --profile app up -d --build bot scheduler`. Compose
   starts the database and applies migrations. Allow a refresh cycle, then
   open the bot in your private chat. Avoid running two pollers on one token.

| Send | What comes back |
| --- | --- |
| `/digest` | A rolling 24-hour report. Sparse days show recent links without forcing a theme. Empty days say so. |
| Reply to that message with `evidence 1` | The first saved source, or an explicit unavailable result if superseded or withdrawn. |
| `/evidence battery storage` | Search eligible public headlines from the past seven days. |
| `/registry NVDA` · `/sourcehealth` | Inspect company aliases or check collection gaps. |

The scheduler also maintains older collection paths. Only enabled public RSS
feeds marked `discovery_enabled` contribute to the digest. Coverage depends
on source availability, filters and collection time. The report considers at
most 250 recent observations. It never requires a verified issuer roster.

## Use the same report in Codex

For a local smoke test, point a Codex stdio MCP entry at the Python environment
above. Replace the example path with the absolute path to your interpreter.

```toml
[mcp_servers.hello_stock]
command = "/absolute/path/to/Hello-Stock/.venv/bin/python"
args = ["-m", "news_agent.digest", "--stdio", "--demo"]
```

Ask Codex to **call `get_daily_digest`, cite the links and explain what remains
uncertain**. This single read-only tool has no arguments and opens no network
listener. The demo stays fictional. Using Codex itself can consume your allowance.

For a real local read, run the server with a restricted read-only `DATABASE_URL`
for a migrated database. Replace `--demo` with `--feed` and the exact HTTPS URL
of an enabled feed, repeating the pair for each feed approved for this client.
Only authorize public headlines and links you may share with the client.
Keep credentials out of command arguments and source control. Compose keeps
PostgreSQL internal, so a host client needs its own authorized database path.

## What remains

The [digest](src/news_agent/digest.py) reuses stored vectors when available
to find possible copies. Text matching works without embeddings. A shared
two-word phrase across three distinct titles and link hosts can suggest one
topic. A human still needs to read the sources and check for contradictions.

Previous deployments retain migrations, source administration, memory, optional
web chat and scheduled reports. Older ranking, extraction, theme approval and
alert experiments stay outside this setup. No extra MCP service, paid model
or automatic message is required. See [the retrospective](docs/experiments-and-retirement.md)
for the evidence behind these choices.
