# Market research

> **Prior release guide.** Start with the [personal digest](../../README.md) for the current setup.
> The older research routes below require their original configuration.

[System design](../architecture.md) · [Ranking](../discovery-mcp.md#deterministic-ranking-contract) · [Evidence rules](evidence-grounding.md)

## Research behavior

The [owner research skills](../telegram-upgrade.md) handle company tickers,
`/research` and `/themes` when enabled. In this chat `/candidates` opens daily
research, `/signals` opens company research and `/researchstatus` opens status.
Public press and discovery leads are labeled separately when the verified roster
is absent. Research runs on demand through MCP skills. Scheduled V2 scoring
and snapshot publication are retired. Existing `/changes`, `/timeline` and
message references remain available through the archive reader. The
historical candidate scorer is unavailable to the private chat agent.
On the compatibility path with both
Telegram v2 switches enabled, `/changes`, `/research`, `/candidates`
and `/researchstatus` read completed changes. `/signals` and `/timeline` read
company history. Replies to a delivered message use its saved revision.
`/sourcehealth` and `/refreshreport` remain administrative diagnostics.

The manual refresh and compatibility paths can still compute attention signals.
The [historical scorer](../../src/news_agent/research/scoring.py) is separate
from v2 materiality. Routine scoring uses neutral values for price and volume.
Explicit evaluation runs can supply price observations. External web research
cannot change a stored assessment.

## Sources

The curated [default source pack](default-sources.json) is enabled by default. Set `DEFAULT_SOURCE_PACK_ENABLED=false` to disable it or supply `DEFAULT_SOURCES_JSON` to override it. `/sourcepack [category]` lists available starter sources.

| Provider | Configuration |
| --- | --- |
| `rss` | Feed URL |
| `twitter`, `newsletter` | Feed-backed account requiring `config.feed_url` |
| `alpha_vantage`, `finnhub`, `polygon` | Corresponding API key in settings |

To add an account, configure its feed and test the source.

```text
/addsource twitter @openai
/sourceconfig 12 feed_url https://example.com/openai-feed.xml
/sourcetest 12
```

Replace `12` with the source ID returned by `/addsource` and use a real feed URL.
Account feeds depend on the configured feed service. Adding an account alone does
not enable native API access.

Per-source `pipeline_tier`, `fetch_interval_seconds`, `max_items`, and `max_item_age_hours` control source polling. Ingestion keeps likely market-impact content using configured categories, keywords, reject terms, and a confidence threshold. Optional LLM classification of uncertain content is disabled by default.

Source health combines freshness, successful fetches, accepted and saved article
volume, and link availability. The scheduler can skip sources below
`SOURCE_HEALTH_MIN_SCORE`. Setting `source_health_override=true` bypasses this check
for a specific source. Diagnose failures with `/sourcetest`, `/sourcehealth`,
`/refreshreport`, and `/trace` before adjusting gates.

## Quality contracts

[Evidence grounding](evidence-grounding.md) defines attribution and confidence behavior. [Evaluation](evaluation.md) describes the versioned prompt corpus, offline contract tests, and live comparison procedure. General news briefs, watchlists, standalone `/stocks` requests, daily recaps, and topic/local personalization are retired surfaces.

## News and sentiment alerts

The optional alert pipeline assesses new events and sustained sentiment changes.
Only immediate decisions can queue messages. Routine labels remain in decision
history. Scheduled research delivery remains paused. The retained V2 summary renderer
can read saved research independently, subject to freshness checks.
Uncertain publication times cannot establish urgency. Sentiment
changes require enough observations and independent sources.

See the [alert runbook](alerts.md) for provider selection, shadow mode, assessment
costs, delivery policy, and troubleshooting. The [architecture walkthrough](../../reports/hello-stock-architecture.html#alerts)
traces one event from collection to Telegram.
