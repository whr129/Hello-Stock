# Which stories and records should Hello Stock keep?

25 December 2026 · [Deployed baseline, PR #46](https://github.com/whr129/Hello-Stock/pull/46) · Read-only production audit and isolated experiments

**Keep PostgreSQL with pgvector. Try a small time index first.** A local index test cut a 24-hour health query from 265 ms to 13 ms. A week of detailed poll counters looks sufficient for diagnosis. Semantic similarity by itself could hide changed facts, so use it to find related coverage. These recommendations have no effect on live retention or delivery.

## When is a story a copy?

The [content key](../../src/news_agent/ingestion/dedupe.py) recognizes a matching title and nonempty body after normalizing case and whitespace. A headline alone is insufficient. [Alert grouping](../../src/news_agent/alerts/evidence.py) connects related reports so the alert service can track revisions. A correction belongs with the original event and still needs its own evidence.

I used [38 labeled synthetic pairs](../../tests/evaluation/story_dedupe.json). A duplicate repeats the same issuer event and facts. A new fact or conflicting metadata makes suppression unsafe. On 18 calibration pairs, each guarded method chose the threshold that found the most copies with zero false merges, breaking ties toward higher thresholds. Both chose 0.90. The remaining 20 pairs stayed separate.

| Holdout rule if used to suppress stories | Copies found / 9 | Distinct stories hidden / 11 | Precision | Recall |
| --- | ---: | ---: | ---: | ---: |
| Exact content alone | 2 | 2 | 50% | 22% |
| Exact content with checks | 2 | **0** | 100% | 22% |
| Event grouping used as a filter | 2 | 8 | 20% | 22% |
| Synonym overlap at 0.80 | 5 | 6 | 45% | 56% |
| Synonym overlap with checks at 0.90 | 3 | 2 | 60% | 33% |
| MiniLM at 0.80 | 7 | 10 | 41% | 78% |
| MiniLM at 0.90 | 4 | 7 | 36% | 44% |
| MiniLM with checks at 0.90 | 4 | 3 | 57% | 44% |

The checks require a body, matching known tickers, a gap of at most 36 hours, compatible fiscal periods and matching sets of numbers, scales, directions and negations. With identical text, they caught a period conflict and an unknown issuer. With [MiniLM](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2), they still missed a buyer/seller reversal, a revenue/profit swap and a new fact. The samples are small and the synonym list and cases share an author. Two correct suppressions give little assurance about future precision.

**Real headlines stress test.** From a local archive of 192 public releases, 72 were earnings releases from AMD, INTC, KLAC, MCHP, NVDA and TER, one per company per calendar quarter in 2024–26. All 396 same-company, different-quarter pairs were distinct. Repetitive headlines produced a median MiniLM cosine of 0.9475.

| Minimum cosine | 0.80 | 0.90 | 0.95 | 0.98 |
| --- | ---: | ---: | ---: | ---: |
| Different-quarter pairs above or at threshold | 375 | 352 | 185 | 63 |
| Remaining after the 36-hour check | 0 | 0 | 0 | 0 |

This deliberately difficult negative control measures title similarity. It cannot estimate live error rates. In a separate read-only sample of 910 eligible public vectors, each of the latest 25 had a different-source, different-URL candidate within 36 hours. None reached 0.80 using the stored `text-embedding-3-small` vectors. Those pairs lack labels. Each model needs its own calibration.

### Next test before changing alerts

1. Keep every source URL and revision. Find the nearest three to five stories within the same issuer, event type, time window and compatible fiscal period using vectors from the same model and dimension.
2. Compare who did what to whom, each metric with its value and unit, transaction status and attribution. Keep corrections, uncertain matches and independent confirmations visible. Count a confirmed syndicated copy once in ranking.
3. Log proposed merges alongside unchanged delivery. Label real pairs by event, split by time, and measure copies caught, distinct facts hidden and missed urgent alerts. Reject any rule that hides a material update. The current data support retrieval only.

## Where storage goes

The [read-only audit](../../scripts/audit-retention.sql) at 08:40 UTC measured **429.3 MiB** on the VPS. Runtime traces were **192.2 MiB** including indexes, about 45% of the database. Two five-second alert workflows accounted for about 96% of all runs.

| Largest relations, including indexes | MiB |
| --- | ---: |
| Runtime runs | 192.2 |
| Market observations | 53.6 |
| Signal snapshots | 37.4 |
| Articles | 34.8 |
| Alert decisions | 26.6 |
| Article embeddings | 23.3 |

The audit counts completed scheduler polls with no message sent or with only an evidence counter. It excludes runs with chat or user identifiers, metadata, steps, errors, alerts, inconsistent timestamps or unrecognized results. A 17-row isolated check selected the three expected counters and protected all 14 other rows.

| Keep detailed polls for | Zero only | All eligible counters including zero | Runs remaining out of 1,079,333 | Eligible share |
| --- | ---: | ---: | ---: | ---: |
| 1 day | 651,918 | 998,403 | 80,930 | 92.50% |
| 3 days | 608,748 | 929,725 | 149,608 | 86.14% |
| **7 days** | **519,230** | **792,074** | **287,259** | **73.39%** |
| 14 days | 368,609 | 551,086 | 528,247 | 51.06% |
| 30 days | 8 | 8 | 1,079,325 | <0.01% |

Seven days preserves a full weekly debugging cycle and the 24-hour health window. Fourteen days keeps 240,988 more counters. The percentages describe rows. [Ordinary vacuuming](https://www.postgresql.org/docs/16/routine-vacuuming.html) generally makes space reusable inside PostgreSQL, so the file may stay the same size.

### Which change makes the health query faster?

The [PostgreSQL 16 probe](../../tests/evaluation/retention_probe.sql) generated 1,036,800 synthetic runs in time order, two every five seconds for 30 days. It used a local 768 MiB container, the existing table indexes, one warm-up and 11 timed reads per variant. All reads returned the expected 34,560 runs and zero failures. The seven-day table was freshly packed. This test excludes concurrent writes and production network latency.

| Local table | Total MiB | Median 24-hour query | Relative speed |
| --- | ---: | ---: | ---: |
| 30 days, existing indexes | 163.7 | 264.9 ms | 1.0× |
| **30 days, add BRIN** | **163.7** | **13.4 ms** | **19.8×** |
| 30 days, add B-tree | 183.7 | 11.7 ms | 22.7× |
| 7 days, existing indexes | 38.3 | 63.3 ms | 4.2× |
| 7 days, add BRIN | 38.3 | 13.3 ms | 19.9× |

**Try a [BRIN index](https://www.postgresql.org/docs/16/brin-intro.html) on `runtime_runs.started_at` first.** It summarizes ranges of pages and added 48 KiB. Production time ordering was strong (correlation 0.9981). B-tree saved a further 1.7 ms at a cost of about 20 MiB. Check query plans, insert latency and p95 under normal churn before choosing permanently.

### Retention by purpose

| Data | Current behavior | Recommendation |
| --- | --- | --- |
| Routine poll counters | 30-day runtime default | Trial seven days plus 90 days of hourly counts. Preserve existing handling for failures, actions and linked records. |
| Discovery-only leads | All 2,773 unlinked leads were under seven days old | Recount at 14 and 30 days. Trial 14 days only if reviewers no longer need older leads. |
| Articles, summaries, prices and legacy signals | 30-day defaults with separate cleanup paths. 3,500 of 16,157 signal snapshots exceeded 30 days. | Check the [legacy pruning path](../../src/news_agent/research/scheduler.py) under scheduled capture before shortening any window. Preserve evidence links. |
| V2 evidence, revisions, decisions and delivery history | No single expiry across the chain. [Research reads](../../src/news_agent/v2/reads.py) allow 366-day intervals. | Keep the full chain for now. Evaluate 400 days for replay, with longer protection for evidence needed by sent reports, withdrawals and pending deliveries. |
| Conversation and memory | Separate [settings](../../src/news_agent/settings.py) | Keep existing policy. Exclude private content from analytical exports. |

**Keep `RUNTIME_RETENTION_DAYS` at 30.** The [general cleanup](../../src/news_agent/storage/repositories.py) also covers other workflows, including completed report receipts. A seven-day trial needs its own filter for poll counters. Before any purge, verify a fresh recovery copy, compare hourly totals and rehearse small batches on an isolated copy. Check that Telegram replies, evidence lookups and replay still resolve. The 90-, 14- and 400-day proposals need usage data.

## Do we need another database?

Keep transactions, source links, delivery state and [pgvector](https://github.com/pgvector/pgvector) in one database. The measured pressure comes mainly from frequent polling. A second service adds synchronization and recovery work. Reconsider it if measured search or replay load degrades the bot after indexing.

For large offline evaluations, [Parquet](https://parquet.apache.org/docs/overview/) is a compact export format. PyArrow 20 with Zstandard and 34,560-row groups stored the synthetic 30-day dataset in **17.6 MiB** and seven days in **4.1 MiB**. Both round-tripped all typed fields and the latest-day count. Files omit PostgreSQL indexes and transaction support. [DuckDB](https://duckdb.org/docs/stable/data/parquet/overview) can query these files directly. Its performance was untested. Export curated public evaluation data only when needed.

## Can freeapi.com supply news?

On the audit date, [freeapi.com](https://freeapi.com/) and its www host both returned HTTP 302 to a [domain sales page](https://www.hugedomains.com/domain_profile.cfm?d=freeapi.com). I found no usable news endpoint or terms. Keep the nine official issuer feeds as the primary alert sources.

[Marketaux's free tier](https://www.marketaux.com/pricing) lists 25 requests per day and three articles per request, at most 75 results before overlap. Its [API](https://www.marketaux.com/documentation) supports ticker and publication-time filters and similar-story grouping. A discovery trial could reserve one retry and use one hourly request. Confirm storage rights first, then measure unique verified leads, issuer coverage and delay against existing collection. No account was created or API key used.

## Reproduce the core checks

Run from the repository root. Use a read-only PostgreSQL connection for the audit and a separate migrated local database named `news_agent_alert_tests` for the synthetic probe. The probe uses temporary tables and rolls back.

```sh
PYTHONPATH=src .venv/bin/python scripts/benchmark_story_dedupe.py
psql -X "$READ_ONLY_DSN" -f scripts/audit-retention.sql
psql -X "$LOCAL_TEST_DSN" -f tests/evaluation/retention_probe.sql
```

The benchmark verifies a digest of the input texts and replays cached cosine scores offline. To refresh them, use the pinned model revision in the fixture, encode each title plus newline plus body on CPU, L2-normalize, then round each pair's dot product to six decimals. The public archive, live aggregates and one-off Parquet measurements are separate dated observations.
