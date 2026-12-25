# Hello Stock data infrastructure

25 December 2026 · [Architecture](../../docs/architecture.md) · [Benchmark](dedup-retention-20261225.md) · [Retention runbook](../../docs/ci-cd.md#routine-poll-retention)

**Keep PostgreSQL and pgvector on the VPS.** The biggest opportunities are getting announcements sooner, verifying more issuers and reducing routine log volume. Keep vector matching available for review. Add an offline Parquet archive only when there is a historical query worth keeping. Keep private Telegram content out of external tracing.

## What the live pipeline delivered

The [read-only audit](../../scripts/audit-pipeline.sql) covers the 24 hours ending at 09:15 UTC on 25 December. It spans a release and a holiday. It excludes private sources and historical imports. The implementation below was tested separately.

| Public collection | Successful poll within 2h | Observations | Missing publication time | First publication to capture, median / p95 |
| --- | ---: | ---: | ---: | --- |
| Official issuers | 9 / 9 | 2, including one revision | 0 | One original, 43.3 hours |
| Official macro | 3 / 3 | 0 | 0 | No releases observed |
| Other public sources | 24 / 31 | 815, including 62 revisions | 61 | 20.8 min / 613.2 min |
| GDELT discovery | 1 / 1 | 2,819 | 2,819 by design | Feed time to capture was 13.9 min / 16.1 min |

**Coverage.** The discovery pool mentioned 47 of 100 tracked companies across 1,662 origins. The 2,819 leads contained 2,453 distinct lowercased, trimmed headlines. A repeated headline alone cannot establish a duplicate. Nine companies have verified issuer feeds, and six are in the ranking experiment. Mentions, verified sources and ranked companies measure different things.

**Freshness.** A successful poll can still return an old story. The only new issuer observation arrived well outside the 30-minute urgency window. Keep it for research. One release cannot establish a typical delivery delay. The 24-hour window ending at 09:10 UTC had zero Telegram deliveries, so end-to-end delivery latency is unknown.

| Completed scheduler task | Completed runs | Median duration | p95 duration |
| --- | ---: | ---: | ---: |
| Nine-issuer collection | 34 | 6.73 s | 7.68 s |
| General alert collection | 847 | 5.88 s | 7.15 s |
| Headline discovery | 96 | 755 ms | 1.35 s |
| Alert assessment poll | 17,232 | 576 ms | 913 ms |
| Delivery poll | 17,232 | 9.9 ms | 14.6 ms |

**593 of 1,440 general collection cycles** reported partial errors. The counters recorded 1,181 source failures and 38,956 source attempts. A cycle can include several failures, and an exception can omit an attempt from the counter.

From 08:39 to 09:15 UTC after the release, 1 of 37 general cycles had partial errors, while all seven issuer cycles completed. That interval is too short to attribute an improvement to the release. All 30 sources with fast-poll history showed a recent success at follow-up. Persist a sanitized per-source failure class and duration so the next incident can be traced.

## Recommended data flow

```mermaid
flowchart TD
    A[Official issuer and macro feeds] --> B{Source, time and content verified?}
    C[Public news and GDELT] --> D[Discovery and source review]
    D -->|Approve a new direct feed| A
    B -->|Missing or uncertain| D
    B -->|Verified| E[(PostgreSQL observations and revisions)]
    E --> F[Group copies and check for corrections]
    F --> G{Fresh and material?}
    G -->|Immediate decision| H[Outbox and delivery recheck]
    H --> I[Telegram]
    E --> J[Research projections and evidence links]
    J --> K[Read-only MCP and Telegram follow-ups]
    E --> L[Stored vectors for related-story review]
    M[Routine poll details] --> N[Hourly counters]
    N -. optional export .-> O[Parquet and DuckDB]
```

| Stage | Engineering decision | Tradeoff and acceptance check |
| --- | --- | --- |
| Collect | Record publisher ID, URL, publisher time, feed time and first observation separately. Measure gaps against issuer archives. | Further polling helps only when the upstream feed is current. Count missing releases even on successful HTTP responses. [Google Dataflow research](https://research.google/pubs/the-dataflow-model-a-practical-approach-to-balancing-correctness-latency-and-cost-in-massive-scale-unbounded-out-of-order-data-processing/) |
| Clean | Retain dated corrections and source identity. Validate every parser change against the previous parser before enabling it. | More history costs space, but supports replay. Compare missing timestamps, wrong issuers and eligible release counts per feed. [Google pipeline reliability](https://research.google/pubs/reliable-data-processing-with-minimal-toil/) and [Uber data quality](https://www.uber.com/blog/operational-excellence-data-quality/) |
| Serve | Keep the urgent path short. Read completed research for follow-ups. Recheck source access and delivery state before sending. | A background model or embedding outage should leave verified collection and earlier evidence available. Retry reads with bounded backoff and jitter. Reconcile unknown sends before retrying. [AWS retry guidance](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/) |
| Store | Keep evidence, provenance, decisions and outbox state together. Aggregate routine polls. | One recovery path and fewer moving parts. Measure database growth, query p95 and write latency before adding infrastructure. [Google SRE on pipeline complexity](https://sre.google/sre-book/data-processing-pipelines/) |

## Implemented and tested locally

### Retention and index

In the earlier storage audit, runtime records occupied **192.2 of 429.3 MiB**. A seven-day cutoff selected 792,074 of 1,079,333 runtime rows, or 73.39%. This is a row count. [PostgreSQL vacuum](https://www.postgresql.org/docs/16/routine-vacuuming.html) usually makes space reusable inside the database.

The scheduler now compacts successful, unlinked, counter-only alert polls after seven days. It keeps 90 days of UTC hourly run and evidence totals. Actions, errors, chat activity and linked traces retain their existing handling. The ordinary trace default remains 30 days. Four batches of 5,000 synthetic polls took 167–265 ms each, preserved exactly 20,000 runs and 30,000 evidence counts, and added zero on retry. Restoring expired details requires a backup.

**BRIN means Block Range Index.** It keeps the earliest and latest times for groups of database pages. A query for yesterday can skip ranges containing only older data. It works well here because rows are nearly time-ordered, with a measured correlation of 0.9981. Recheck this under churn. [PostgreSQL BRIN](https://www.postgresql.org/docs/16/brin-intro.html)

| Local 24-hour health query | Median with 30 days of rows | Extra index space |
| --- | ---: | ---: |
| Existing indexes | 269.4 ms | — |
| **BRIN on started_at** | **13.5 ms** | **48 KiB** |
| B-tree on started_at | 13.0 ms | 20 MiB |

The [repeatable PostgreSQL probe](../../tests/evaluation/retention_probe.sql) used 1,036,800 chronological synthetic rows, one warm-up and 11 timed queries. BRIN was about 20 times faster than the baseline. A packed seven-day table with BRIN took 11.9 ms. These are local medians without production write contention.

### Semantic deduplication

The alert path now recognizes limited financial paraphrases from one publisher. It checks issuer, publication time, trust context and provider identifiers, then compares both title and body after ordered term substitutions. A new amount, actor, negation or additional fact keeps the evidence distinct. Revisions stay in the audit. In a simulated issuer flow, two URLs used one assessment. A later correction triggered another decision and canceled the stale queued alert.

| Rule on 20 previously reviewed synthetic cases | Copies recognized / 9 | Distinct stories hidden / 11 |
| --- | ---: | ---: |
| Guarded exact match | 2 | 0 |
| Guarded exact plus same-publisher rewrites | 3 | 0 |
| Guarded MiniLM at 0.90 | 4 | 3 |
| MiniLM alone at 0.90 | 4 | 7 |

The [comparison](../../scripts/benchmark_story_dedupe.py) assumes one publisher for the rewrite test and holds the guarded exact baseline constant. These cases informed the implementation, so this is a regression check. Six paraphrases were missed. Keep independent publishers visible and label new real-world pairs before expanding suppression.

The [pgvector review query](../../scripts/review-story-candidates.sql) finds up to three earlier stories per observation within 36 hours, for the same issuer set, event type, fiscal period and model. It runs on demand. No eligible direct-issuer observation in the seven-day live sample had a stored vector. A synthetic database test verified isolation by model, period, time and source access. Measure embedding coverage before spending money on vector infrastructure.

## Where should logs live?

| Option | Recommended use | Cost and constraints |
| --- | --- | --- |
| PostgreSQL and rotating container logs | **Use now.** Keep workflow outcomes and delivery receipts queryable. Use container logs for diagnostics. | The existing [Compose configuration](../../docker-compose.yml) caps logs at three 10 MiB files per service. No additional service. |
| Parquet and DuckDB | Export selected public evaluation data and aggregates when long-range analysis needs them. | Parquet is a file format. [DuckDB can scan selected columns and filter rows](https://duckdb.org/docs/stable/data/parquet/overview). The synthetic 30-day export was 17.6 MiB compressed. It omitted indexes and transaction history. Verify row counts, window, schema and checksum before accepting an export. |
| MongoDB time series | Defer. Reconsider for a separate, high-volume measurement workload. | A second service needs backups and monitoring. MongoDB time-series collections have [transaction and unique index restrictions](https://www.mongodb.com/docs/manual/core/timeseries/timeseries-limitations/), and [bucket expiry is asynchronous](https://www.mongodb.com/docs/manual/core/timeseries/timeseries-automatic-removal/). |
| OpenTelemetry | Add opaque trace IDs and allowlisted metrics for each stage. | [Redact before export](https://opentelemetry.io/docs/security/handling-sensitive-data/). Bound queues and count dropped traces. [Exporter failure](https://opentelemetry.io/docs/collector/resiliency/) must never interrupt alerts or erase receipts. |
| Langfuse | Optional LLM cost, latency and evaluation UI after redaction. | [Self-hosting](https://langfuse.com/self-hosting/deployment/docker-compose) specifies seven services and at least 16 GiB of RAM. This VPS has about 4 GiB. [Cloud Hobby](https://langfuse.com/pricing) lists 50,000 units monthly. Its 30-day [access window](https://langfuse.com/faq/all/data-access-vs-data-retention) leaves older data stored. |

If using Langfuse later, send only model, version, token counts, cost, latency, outcome and an opaque trace ID. Exclude chat text, memories, article bodies, credentials, user identifiers and tool arguments. No external telemetry or extra database was enabled.

## What to optimize next

| Priority | Experiment and proposed acceptance test |
| --- | --- |
| 1. Correctness | Reconcile issuer URLs against dated press rooms for 20 trading days. Target zero missing material corrections, wrong issuers or duplicate sends. Count known releases missed by each collector. |
| 2. Latency | Current issuer polling is every five minutes while alerts are on. Measure publisher → capture → decision → delivery separately. Test a two-minute interval on two issuers if permitted, with conditional requests and per-host backoff. Target p95 capture under five minutes for newly published releases without higher error rates. |
| 3. Breadth | Keep the 100-company scope. Add five direct feeds at a time using gaps in verified coverage and independent discovery leads. Compare unique dated releases per issuer and per 1,000 requests. Test [Nasdaq trading halts](https://www.nasdaqtrader.com/Trader.aspx?id=TradeHaltRSS) separately. Keep [Fed](https://www.federalreserve.gov/feeds/feeds.htm) and [BLS](https://www.bls.gov/feed/) macro releases distinct from company news. |
| 4. Storage | After deployment, compare hourly counts with detail, verify evidence replies, and measure seven days of table growth, query p95 and cleanup latency. Keep discovery and research history until review and replay requirements are measured. |

Two collection limits deserve attention. The [issuer task](../../src/news_agent/scheduler/jobs.py) currently requests three recent releases per issuer and processes issuers sequentially. Test bounded catch-up after an outage. [GDELT describes a rolling 15-minute feed](https://blog.gdeltproject.org/announcing-the-gdelt-article-list-rss-feed/), while the scheduler waits 905 seconds and the collector enforces a 15-minute minimum. Record feed-window gaps and test recovery from timestamped files before changing request frequency.

## Repeat the measurements

Run from the repository root with a read-only PostgreSQL connection. Use the separate [disposable test database](../../tests/README.md) for migrations and the synthetic performance probe. The full local suite passed 807 tests with the optional live source check skipped. The provider and Telegram calls in the correction test are simulated.

```sh
psql -X "$READ_ONLY_DSN" -f scripts/audit-pipeline.sql
psql -X "$READ_ONLY_DSN" -f scripts/audit-retention.sql
psql -X "$READ_ONLY_DSN" -f scripts/review-story-candidates.sql
PYTHONPATH=src .venv/bin/python scripts/benchmark_story_dedupe.py
psql -X "$LOCAL_TEST_DSN" -f tests/evaluation/retention_probe.sql
```
