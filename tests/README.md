# Tests and evaluation

For discovery, use the [component benchmarks](../docs/discovery-evaluation.md)
and [offline scoring guide](evaluation/discovery/README.md). No API key or
database is needed to score recorded cases.

The [news benchmarks](evaluation/benchmarks/README.md) preserve labeled inputs and
offline scoring. Write new experimental runs under `data/evaluations/`.

- `unit/` covers isolated contracts and adapters. It also contains Telegram
  conversations, MCP round trips and other workflows with local transports.
- `regression/` covers past failures and end-to-end flows, including ingestion,
  scoring and delivery against disposable PostgreSQL.
- `evaluation/` holds the quality benchmarks, recorded prompts and opt-in source checks.

Prefer an assertion on an existing workflow when it already exercises the behavior.
Add a separate case for a distinct failure, boundary or regression. Pytest runs
async tests automatically through `asyncio_mode = "auto"`.

Run from the repository root after installing `.[dev]`:

```bash
PYTHONPATH=src .venv/bin/pytest -q
PYTHONPATH=src .venv/bin/pytest -q tests/unit
PYTHONPATH=src .venv/bin/pytest -q tests/regression
PYTHONPATH=src .venv/bin/pytest -q tests/evaluation
PYTHONPATH=src .venv/bin/ruff check .
```

The default suite runs offline; source validation is skipped unless enabled explicitly:

```bash
LIVE_SOURCE_VALIDATION=1 PYTHONPATH=src .venv/bin/pytest -q tests/evaluation/test_source_pack_live.py
```

Run answer evaluation against a migrated, populated evaluation database:

```bash
PYTHONPATH=src .venv/bin/python -m news_agent.evaluation.runner --cases tests/evaluation/market_research_cases.jsonl
```

The evaluator executes the application graph and can write conversation and research data;
use an isolated database. Live judging needs `OPENAI_API_KEY` and `EVAL_LLM_ENABLED=true`.
Deterministic fallback checks answer shape, not answer quality. See the
[evaluation guide](../docs/market-research/evaluation.md) for acceptance criteria.

The offline suite does not prove live feed availability, model answer quality, PostgreSQL
transaction behavior, or pgvector retrieval. CI runs `alembic upgrade head` followed
by `alembic check` on an empty PostgreSQL database. The schema regression also
checks that an upgrade refuses missing history or loss of public ID uniqueness
and retains separate sources sharing an article URL.

Alert transaction and pipeline tests require a disposable PostgreSQL database named
`news_agent_alert_tests` on localhost, with pgvector available. These tests truncate alert
tables and exercise migration downgrade/upgrade; never point them at application data.
CI runs them on its dedicated database with Python 3.12. To run them locally,
use a migrated disposable database.

```bash
NEWS_AGENT_TEST_DATABASE_URL=postgresql+asyncpg://news_agent:news_agent@localhost:5433/news_agent_alert_tests \
  PYTHONPATH=src .venv/bin/pytest -q
```
