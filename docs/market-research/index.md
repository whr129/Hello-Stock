# Market research

The assistant ranks market attention and explains the supporting evidence. It does
not recommend trades. See the [README](../../README.md) for all commands and
[architecture](../architecture.md) for the execution flow.

## Research behavior

- `/research` updates research analysis from stored content and returns candidates. It is not a substitute for `/refresh all` when ingestion has not run.
- `/candidates` lists up to three ranked candidates by default.
- `/signals <ticker>` explains a ticker's stored signal, components, evidence, gaps, and score movement.
- `/researchstatus` shows recent research/refresh runs and source availability.
- `/sourcehealth` reports source quality and failures.
- The scheduler delivers a daily report of recent stored candidates to Telegram
  using the [daily report settings](../../README.md#daily-research-report).
  Use `/refreshreport` to request refresh diagnostics.

The [scorer](../../src/news_agent/research/scoring.py) combines mention velocity,
source diversity, recency, price momentum, volume, theme persistence, source trust,
evidence quality, and novelty. The scorer sets `semantic_similarity` to zero but
includes its configured weight in the denominator of the weighted average.
Missing price or volume data gives the corresponding component a neutral score.

The [evidence rules](evidence-grounding.md) determine which signals appear.
A high attention score can still fall short on independent sources or working links.
Optional company web research (`RESEARCH_WEB_ENABLED`) adds external evidence to a
report without changing the stored score.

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
It can queue an immediate alert, add context to the daily report, or record a decision
to ignore the event. Uncertain publication times cannot establish urgency. Sentiment
changes require enough observations and independent sources.

See the [alert runbook](alerts.md) for provider selection, shadow mode, assessment
costs, delivery policy, and troubleshooting. The [architecture walkthrough](../../reports/hello-stock-architecture.html#alerts)
traces one event from collection to Telegram.
