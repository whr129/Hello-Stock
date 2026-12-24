# V1 architecture archive

This document preserves the application behavior at revision
[`99a66f8`](https://github.com/whr129/Hello-Stock/tree/99a66f863d725d97c9b6e62fce2f9ee39f051151),
the baseline for the v2 migration. Defaults below describe that release. Consult the current [architecture](architecture.md),
[migration checklist](../reports/hello-stock-architecture.html#release) and [deployment guide](ci-cd.md)
for subsequent implementation and operating steps.

```mermaid
flowchart TD
    User[Telegram conversation] --> Bot[Bot process and LangGraph supervisor]
    Bot --> Router[Commands or main agent]
    Router --> Harness[Permitted tools and domain handlers]
    Harness --> Research[Research and general web search]
    Harness --> Admin[Sources, memory and runtime administration]
    Research <--> DB[(Shared PostgreSQL and pgvector)]
    Admin <--> DB
    Feeds[Feeds and market providers] --> Refresh[Scheduler refresh graph]
    Refresh --> DB
    DB --> Daily[Daily attention report]
    DB --> Assess[Optional alert assessment]
    Assess --> Policy[Host delivery policy and durable outbox]
    Daily --> User
    Policy --> User
    Bot <--> Memory[User-scoped conversation and durable memories]
    Memory <--> DB
```

The bot and scheduler were separate Python processes sharing one database.
Each owned a connection pool. Chat used a supervisor graph, while scheduled and
manual refreshes used a separate ingestion graph. A manual `/refresh` ran in the
bot process. There was no incoming research MCP service for Codex. The optional
harness MCP integration connected outward to configured tools.
[Preserved architecture](https://github.com/whr129/Hello-Stock/blob/99a66f863d725d97c9b6e62fce2f9ee39f051151/docs/architecture.md).

| Surface | V1 behavior |
| --- | --- |
| Chat and administration | Known commands routed to research, source/memory or runtime handlers. Free text and unknown commands reached the main agent, with general web search available. Financial guardrails and optional reflection reviewed replies. |
| News collection | Due price, breaking-feed and daily-feed pipelines ran through normalization, relevance filtering, deduplication, storage, embeddings, summaries, mention extraction and scoring. Bounded source failures could leave partial coverage. |
| Company and theme research | `/research` recomputed analysis from stored content. `/candidates` read ranked snapshots. `/signals <ticker>` explained historical signals and evidence. Weak evidence could be explained even when it did not qualify for the candidate list. |
| Daily report | The bulk scheduler checked the configured local report date after refresh and memory work. Reports used recent 24-hour signals and validated links. The default time was 18:00 America/Toronto. A slow refresh could delay delivery. |
| Runtime | Runs, steps, errors, source health and delivery state were inspectable through commands and CLI. Operator error notifications had a separate destination setting. |

The [attention scorer](https://github.com/whr129/Hello-Stock/blob/99a66f863d725d97c9b6e62fce2f9ee39f051151/src/news_agent/research/scoring.py)
combined configurable weights for mention velocity, source diversity, recency,
price and volume, trust, evidence quality, theme persistence and novelty.
Its semantic-similarity component was fixed at zero. Evidence qualification and
link checks could restrict publication independently of the numeric score.

When enabled, alerts ran three tasks alongside the bulk loop. Collection saved
eligible global-source articles, assessment grouped evidence and reserved budget,
and dispatch sent approved outbox entries. The selected provider was Jev through
OpenRouter or the native OpenAI Decisions adapter. Provider selection was explicit.
The model's requested delivery action still passed host freshness, confidence,
cooldown, hourly-limit and quiet-hour policy. Shadow mode could incur assessment
charges while suppressing immediate delivery. Turning off a feed's fast collection
did not exclude its bulk-ingested articles from assessment.
[Preserved alert rules](https://github.com/whr129/Hello-Stock/blob/99a66f863d725d97c9b6e62fce2f9ee39f051151/docs/market-research/alerts.md).

Fallbacks were part of the product contract. The main agent could use deterministic
routing through the same executor when a model response was unavailable. Empty
semantic memory retrieval fell back to recent memories. A daily report with no
configured destination selected the latest user chat when starting a run. Alerts
used their explicit destination, then the report destination, then the latest user
chat. Missing tokens or destinations prevented delivery.
[Main-agent fallback](https://github.com/whr129/Hello-Stock/blob/99a66f863d725d97c9b6e62fce2f9ee39f051151/src/news_agent/agent/main_agent.py)
and [alert destination](https://github.com/whr129/Hello-Stock/blob/99a66f863d725d97c9b6e62fce2f9ee39f051151/src/news_agent/alerts/destination.py).

V1 persisted report text, destination and chunk count under a local-date lock.
Retries resumed after confirmed chunks. A crash between Telegram acceptance and
the database checkpoint could duplicate a daily-report chunk. Alert dispatch had
stricter uncertainty handling and left ambiguous sends `unknown` for reconciliation.
[Daily delivery](https://github.com/whr129/Hello-Stock/blob/99a66f863d725d97c9b6e62fce2f9ee39f051151/src/news_agent/scheduler/reports.py)
and [alert delivery](https://github.com/whr129/Hello-Stock/blob/99a66f863d725d97c9b6e62fce2f9ee39f051151/src/news_agent/alerts/delivery.py).

Interactive memory retained a rolling chat window and user-scoped durable facts.
Defaults were 20 messages, 30-day session retention, and consolidation eligibility
after 20 new user messages. Scheduled and CLI profiles disabled conversation memory
by default. Harness profiles and the executor constrained capabilities, allowed
effects, arguments, deadlines and budgets. A model suggestion did not expand those
permissions. This was application policy enforcement, without a universal interactive
approval dialog for every operation.
[Harness permissions](https://github.com/whr129/Hello-Stock/blob/99a66f863d725d97c9b6e62fce2f9ee39f051151/src/news_agent/harness/executor.py).

The schema ended at `0007_market_alerts`. Shared storage included sources, articles,
article revisions, vectors, summaries, entities, mentions, market and signal
snapshots, theme memories, users, conversation memory and runtime traces. Durable
alert tables held events, decisions, budget reservations, sentiment snapshots and
delivery checkpoints. Resetting the database would lose those contracts even if
both processes restarted successfully.
[Application tables](https://github.com/whr129/Hello-Stock/blob/99a66f863d725d97c9b6e62fce2f9ee39f051151/src/news_agent/storage/models.py)
and [alert migration](https://github.com/whr129/Hello-Stock/blob/99a66f863d725d97c9b6e62fce2f9ee39f051151/migrations/versions/0007_market_alerts.py).

A successful `main` publication formerly triggered deployment automatically.
The workflow uploaded Compose and scripts, then deployed an immutable application
digest. The old script pulled PostgreSQL along with the application, backed up
before stopping workers, and used a short stop timeout. It had no saved-bundle
application rollback controller. These are historical behaviors, not instructions
for a new release.
[Former deployment workflow](https://github.com/whr129/Hello-Stock/blob/99a66f863d725d97c9b6e62fce2f9ee39f051151/.github/workflows/publish-container.yml)
and [former deployment script](https://github.com/whr129/Hello-Stock/blob/99a66f863d725d97c9b6e62fce2f9ee39f051151/scripts/deploy-production.sh).

| V2 change | Relationship to v1 |
| --- | --- |
| Manual promotion and saved release bundles | Replace automatic production deployment. Keep the existing database identity and rehearse the old application against additive migrations. |
| Dated 500-company roster, observations and event revisions | Add provenance beside legacy articles and research tables. The quote universe remains independently configured. |
| Event materiality and frozen company/industry projections | Replace scheduled attention rankings and redirect Telegram research commands. Alert spending remains separate. |
| Private read-only MCP and Telegram evidence replies | Share completed results with Codex and pin report replies to their original evidence. Existing unrelated chat remains available. |
| Explicit private v2 report destination and unknown-send handling | Replace destination fallback and ambiguous retry behavior on the enabled v2 report path. |
| Theme discovery and private feedback | Add reviewed candidate topics and ratings without automatic publication or policy tuning. |

## How we migrated

1. Inventory the running image, database volume, schema head and active jobs. Check
   the report recipient, confirmed chunks, alert deliveries and spend reservations.
   Save configuration privately. Never put production values in this archive.
2. Restore a dump offline and test the original database extension version on an
   isolated copy. Apply the additive upgrade twice. Compare legacy row counts,
   report and alert checkpoints and budgets. Check both application versions with
   outbound access disabled. Interrupt and resume a test import.
3. Pin the published image by digest. Stop the bot and scheduler, keep PostgreSQL
   online, verify the final dump and an encrypted off-host copy, then apply
   migrations 0008 and 0009. Check the original volume and delivery state again.
4. Register a reviewed, dated roster before publishing company coverage. Capture
   new evidence and copy retained articles in bounded, resumable batches. Keep
   missing timestamps and partial history explicit. Reuse matching vectors only.
   Imported observations alone never create breaking events.
5. With `CHANGE_CAPTURE_ENABLED` and `V2_REPORTS_ENABLED`, scheduled refreshes
   stop after deterministic classification, storage and capture. This retires
   scheduled v1 summaries, embeddings, mention scoring and rankings. Manual
   refresh, source administration, memory, prices and alert delivery still share
   code and data with the earlier release.
6. Enable the private Telegram view with `V2_TELEGRAM_ENABLED`. Verify a completed
   projection, its evidence and the configured private recipient before allowing
   scheduled delivery. A direct event can be displayed as unassessed. Keep paid
   research and quality claims gated on the evaluation plan.
7. Verify a single bot and scheduler, the new schema, healthy refreshes and no
   duplicate deliveries. Remove isolated rehearsal resources and retired workers.
   Retain the shared database, upgrade chain and protected recovery material.

These steps describe the migration procedure. Live completion, exceptions and
monitoring evidence belong in the private deployment record.

### Recovery boundary

Rollback uses the current controller and a verified previous image/configuration
bundle. Disable the affected v2 features, reconcile uncertain sends and restart the
compatible application against the expanded schema. Keep the evidence and recovery
archives. Downgrading migrations 0008 or 0009 deletes their v2 tables and requires a
separate recovery decision. The current [rollback procedure](ci-cd.md#failure-and-application-only-rollback)
is authoritative for execution.
