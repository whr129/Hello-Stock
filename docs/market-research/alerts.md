# Market alert runbook

[Architecture](../architecture.md#fast-market-alerts) · [Research guide](index.md) · [Deployment](../ci-cd.md)

The scheduler collects events and indicator changes from existing sources. The selected
model classifies the evidence. Application policy decides whether an immediate message
may be sent. The daily research report and operator error notifications have separate
switches.

Syndicated copies of the same title and body count once within an event.
Comparison ignores case and whitespace. A matching headline alone is insufficient.
A verified primary source takes priority when selecting a citation for identical
text. The alert audit retains the source rows. Independent reporting can still
corroborate the event under the normal trust and freshness rules.

For guidance, dividends and buybacks, the alert service also recognizes a small
[set of equivalent financial terms](../../src/news_agent/ingestion/dedupe.py).
The title and body must match in order after those substitutions. They need a
number in the body, one matching ticker, the same publisher and trust context,
compatible identifiers and a publication gap of at most 36 hours. The dedicated
issuer collector uses a page URL as its release locator. A separate provider
release ID remains significant. Revisions, corrections and clipped excerpts
are ineligible for this extra comparison. A correction on a retained alias
can supersede an unsent alert. Both URLs remain in the event audit.

For wider paraphrases, run [the read-only candidate query](../../scripts/review-story-candidates.sql)
with a PostgreSQL account that can read public evidence. It compares stored
vectors from the same model for current, directly linked issuer observations
of the same event type and fiscal period. It returns up to three earlier
neighbors per observation, scoped to the latest 500 from seven days. Review
the source claims before labeling a pair. No vector score authorizes suppression.

## What reaches Telegram

| Decision | Action |
| --- | --- |
| `immediate_alert` | Check confidence, trusted corroboration, freshness and delivery limits. Recheck evidence before sending. |
| `daily_report` | Retain for audit and sentiment history. No notification or separate daily queue. |
| `ignore` | Record the assessment without delivery. |

The optional [daily summary](../v2-telegram.md#delivery-and-recovery) reads
ranked research independently. A routine classification never guarantees inclusion.
`/alerts` shows delivery activity, immediate decisions and unfinished or failed
assessments. Routine and ignored results remain available to evaluation.

Group by event to keep copies from generating multiple interruptions or votes.
Matching considers the company, event type, release identifiers, URL and headline.
A revision counter or timestamp edit alone keeps the original judgment and
expiry. A corrected claim or new independent evidence can warrant reassessment.

## Start in shadow mode

1. Apply `alembic upgrade head` before starting the scheduler. Migration
   `0007_market_alerts` adds article revisions and provider metadata, events, decisions,
   budget reservations, sentiment snapshots, and a delivery queue.
2. Pick one assessment provider. Keep its key in `.env` or the process environment.
   Never include it in source configuration, command output, or a report.
3. Choose the destination and budget, enable assessment, and restart the scheduler.
   Keep shadow mode on while reviewing the first decisions.

| `MARKET_ALERT_DECISION_PROVIDER` | Credential | Decision model |
| --- | --- | --- |
| `jev` (default) | `OPENROUTER_API_KEY` | `JEV_MODEL` defaults to `typesafe/jev-1.14` |
| `openai` | `OPENAI_API_KEY` | The native adapter uses `gpt-6-luna` |

This example opts into OpenAI assessment. **Shadow assessments can incur charges.**
Leave `MARKET_ALERTS_ENABLED=false` to keep the alert tasks off.

```dotenv
MARKET_ALERT_DECISION_PROVIDER=openai
MARKET_ALERT_STRICT_SOURCES=true
MARKET_ALERTS_ENABLED=true
MARKET_ALERT_SHADOW_MODE=true
MARKET_ALERT_CHAT_ID=0
JEV_MONTHLY_BUDGET_USD=5
JEV_REQUEST_RESERVE_USD=0.025
```

Exported environment variables take precedence over `.env`. Both override the
corresponding [harness profile settings](../harness.md). Restart the affected processes
after configuration changes. For Compose, recreate the services with the new environment.

## Check credentials and inspect decisions

```bash
news-agent-alerts check-credentials
news-agent-alerts inspect
```

The credential check uses the configured alerts profile. `--provider openai` or
`--provider jev` changes only this check. Both checks omit the key and raw response.

- **OpenAI** makes one small paid synthetic decision outside the monthly alert budget.
  It checks model access and prints estimated cost. It creates no alert event or Telegram
  delivery. Verify API billing separately from any ChatGPT subscription.
- **Jev** checks the OpenRouter [current-key endpoint](https://openrouter.ai/docs/api/api-reference/api-keys/get-current-api-key).
  It makes no paid decision request and does not establish model access.

`inspect` reads counts and statuses without printing article text or Telegram payloads.
Use `/alerts` to inspect recent decisions and deliveries. `news-agent-alerts once` runs
a collection, assessment, and dispatch cycle when alerts are enabled. It respects the
same budget, shadow, and delivery settings as the scheduler and can send real messages.

## Collection and policy

The default pack omits the CFTC general and enforcement feeds while the
[agency's RSS service is suspended](https://www.cftc.gov/RSS/index.htm).
On existing installations, disable both global source records to stop fast and
scheduled polling. Removing a default alone leaves stored sources active.

| Control | Default | Effect |
| --- | --- | --- |
| `MARKET_ALERT_STRICT_SOURCES` | `true` | Require approved, verified releases before assessment and again before delivery |
| `MARKET_ALERT_POLL_SECONDS` | 60 | Interval for checking due global sources |
| `MARKET_ALERT_DISPATCH_SECONDS` | 5 | Interval for the separate assessment and delivery tasks |
| `MARKET_ALERT_MAX_AGE_MINUTES` | 30 | Freshness limit for urgent evidence |
| `MARKET_ALERT_MIN_CONFIDENCE` | 0.70 | Confidence threshold for delivery |
| `MARKET_ALERT_COOLDOWN_MINUTES` | 60 | Cooldown between related alerts |
| `MARKET_ALERT_MAX_PER_HOUR` | 5 | Delivery cap per hour |

On upgrade, replace any explicit `MARKET_ALERT_STRICT_SOURCES=false` in the
runtime environment. False permits broader public articles to reach paid review.
The configured official set covers the monetary policy, CPI and employment
releases plus [nine issuer sources](../v2-data.md#direct-issuer-collection).
Issuer alerts require the feed's own company. Research roster membership does not
limit the nine feed owners that can qualify for alert review.
One verified primary source with trust of at least 0.85 suffices. Otherwise,
require two independent publisher domains with trust of at least 0.70 each.

Globally owned breaking sources qualify for fast polling by default. Source settings
`alert_enabled`, `alert_poll_seconds`, and `provider_min_interval_seconds` control
fast collection and pacing. Paid providers also retain `fetch_interval_seconds`.
Alert timestamps are independent of bulk refresh timestamps. Missing publication
times cannot establish urgent freshness.

**Cost caveat.** Setting `alert_enabled=false` skips the [fast collector](../../src/news_agent/alerts/collector.py)
for that feed. The [assessment service](../../src/news_agent/alerts/service.py) can still
use articles from regular ingestion for enabled global sources. The hourly limit counts
[alert deliveries](../../src/news_agent/alerts/delivery.py) per destination. One delivery
can span multiple Telegram messages. The monthly budget limits paid assessments.
Disable market alerts to stop those tasks.

Configure `MARKET_ALERT_QUIET_START` and `MARKET_ALERT_QUIET_END` together in `HH:MM`
using `MARKET_ALERT_TIMEZONE`. With `MARKET_ALERT_CRITICAL_OVERRIDE=true`, qualifying
Jev decisions may bypass quiet hours. OpenAI decisions observe quiet hours.

The two providers share monthly assessment reservations across workers. Both use the
`JEV_*` budget settings. Exhaustion blocks paid assessment. Unknown costs consume the
reservation conservatively. These limits exclude research calls and other providers’ fees.

## Enable delivery or roll back

Set `MARKET_ALERT_CHAT_ID` to the private owner's ID and confirm bot access.
The [single-user rule](../v2-telegram.md) also applies to queued deliveries.
Zero reuses a positive `DAILY_RESEARCH_REPORT_CHAT_ID`. Negative targets and missing
destinations disable sending. Conversation history never selects a recipient.

A correction replaces an older pending or retryable, definitely unsent revision
under the same recipient lock. Confirmed, uncertain and partially sent messages
retain their cooldown and reconciliation rules. Each sequential assessment gets
its own lease clock. The evidence cutoff stays fixed for the batch.

Review recent decisions in shadow mode. Set `MARKET_ALERT_SHADOW_MODE=false` and
restart the scheduler to enable immediate delivery. Verify a **fresh event**. Enabling
delivery does not replay old shadow decisions. To stop assessment, disable alerts.
To switch back to Jev, explicitly select `jev` and configure a working OpenRouter key.
A failed model call never triggers a switch to the other provider.

## Diagnose failures

| Symptom | Check first |
| --- | --- |
| Missing events | Inspect `/sourcehealth`, publication times, source ownership, and polling settings. |
| Blocked assessments | Inspect the chosen provider, credential status, permissions, input size, freshness, and available monthly budget. |
| Immediate decision with no delivery | Check shadow mode, destination, confidence, corroboration, quiet hours, cooldown, and hourly limits. |
| Delivery marked `unknown` | Check the destination chat before taking action. Automatic replay could duplicate an accepted message. |
| HTTP 401 from the model provider | Repair the selected model credential. Changing news sources cannot resolve this. |

Repeated HTTP 401 responses from a **news source** can quarantine it automatically.
Preview the affected sources with `news-agent-alerts cleanup-unauthorized`. Add
`--write` only after reviewing the result. The command disables confirmed sources in
the database and preserves article history.

See the [delivery policy](../../src/news_agent/alerts/policy.py),
[database flow tests](../../tests/regression/test_market_alert_flow_postgres.py), and
[historical OpenAI evaluation](../../reports/eval/openai_decisions_migration_20261124.md)
for the implementation, failure scenarios, and limits of synthetic evidence.
