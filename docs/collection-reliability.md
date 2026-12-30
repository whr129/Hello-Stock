# Collection reliability

[Architecture](architecture.md) · [Publication time repair](publication-time-repair.md) · [Read-only audit](../scripts/audit-pipeline.sql)

## What happens when a feed fails

```mermaid
flowchart LR
    Due{Enabled and due?} -->|Yes| Gate{Cooldown expired?}
    Gate -->|No| Wait[Skip until a later poll]
    Gate -->|Yes| Get[Fetch and validate]
    Get -->|Failure| Log[Record failure and retry deadline]
    Log --> Wait
    Get -->|Valid response| Store[Commit evidence and record recovery]
    Get -->|Partial issuer release| Partial[Keep usable items and record failure]
    Partial --> Hold[Hold coverage watermark]
    Get -->|Unchecked pages over budget| Pending[Continue at normal cadence]
    Pending --> Hold
```

Migration `0013_source_poll_health` adds a nullable field to each source.
Fast and bulk collection share the same deadline. Issuer and discovery feeds use
the same failure history, with their own polling intervals. Each source keeps
the last 32 failures and first successful polls after failures. The row identifies
the source. Each event contains the time, collector, duration, error code or
recovery, and earliest retry time. Routine successes keep their existing counters.

| Condition | Action |
| --- | --- |
| Network failure, timeout, HTTP 408 or 5xx | Bulk collection retries within `SOURCE_FETCH_MAX_ATTEMPTS` (default 3), starting at `SOURCE_FETCH_RETRY_BACKOFF_SECONDS` (default 2). Delays double with up to 25% jitter, capped at 30 seconds. Other collectors retry on later scheduled polls. |
| HTTP 429 or a valid `Retry-After` | Release the worker and wait until at least the provider deadline. Accept seconds or an HTTP date. |
| Repeated failed polls | Start at 60–75 seconds and double. After three failures wait at least 15 minutes. Local delay caps are 15 minutes for research-enabled feeds and one hour otherwise. Longer provider limits and normal polling intervals still apply. |
| HTTP 401 or 403 | Wait five minutes after the first denial. Repeated denial uses the local cap and flags the source for review. The existing two-401 quarantine can still disable a source. GDELT retains its 24-hour access-denial and one-hour throttle minimums. |
| First clean poll | Clear the active incident with the successful write. A late result from before a newer success cannot reopen the incident. |

## Bounded issuer catch-up

Each poll examines up to 200 RSS entries. Inline release text is captured without
using the original-page budget; the scheduler still permits only three page
requests per issuer per poll. Previously, the first three usable entries ended
the scan and could hide older releases or corrections indefinitely.

For page-only entries, recent persisted observations identify previously captured
URLs. Unseen releases from the last 72 hours go first, with one request reserved to recheck a known
page for corrections. Separate cursors rotate both queues, including failed
pages, and persist in source configuration in the capture transaction. A one-page
budget rotates the full queue. Repeated URLs still pass through immutable revision
handling; the collector does not send Telegram messages directly.

The collector saves successful checks for the current feed only (up to 200
fingerprints and timestamps). A changed URL, title, date or teaser requires a
new check. Pages deferred by the request limit stay on the normal schedule.
Coverage requires every current page to have been checked in the past two hours.
At three requests per poll, the five-minute alert schedule can recheck about 72
pages in that window. The 15-minute schedule with alerts off can recheck about
24. Larger feeds or repeated failures can keep coverage incomplete. Investigate
persistent `pending_issuer_pages` before relying on the coverage count.
The oldest successful check sets the watermark. Failures discard that page's check.

Invalid timestamps, unknown links, missing text and entries beyond the 200-entry
scan still trigger backoff and hold the watermark. Tesla's dated webcasts,
recognized quarterly index and webcast nodes, and shareholder voting page are
counted separately and never fetched as releases. Before results appear, a
quarterly calendar card must contain only the matching quarter, year and
earnings date. Its visible date must agree with the timestamp. Review new URL patterns before
allowing them. The [latency audit](../scripts/audit-issuer-capture.sql) separates
pending sweeps, failed polls and live originals from archive arrivals.

Catch-up does not reconstruct
releases already removed from RSS. The known-URL lookup uses at most 2,000 recent
observations per source; older URLs may be treated as unseen and fetched again.
Feed-to-archive reconciliation remains necessary to measure omitted disclosures.
A healthy HTTP response alone does not prove timely capture or complete coverage.

## Operator checks

- `scheduler_trace_diagnostics` separates running rows older than 24 hours from recent rows older than 15 minutes. Historical rows are split by whether a later run of the same scheduler workflow has a recorded terminal status and completion time at the cutoff. Neither age nor a later completion establishes whether the old process is alive. Existing totals and scheduler gap warnings remain unchanged.
- Periodic trace writes have a two-second timeout. Jobs write their terminal status even if recording an error fails. A failed status write gets one retry with a one-second timeout. The scheduler never repeats an operation to repair its trace. A committed terminal status survives late cleanup.
- Cancellation propagates after at most one second of cooperative cleanup. An interrupted operation gets a `cancelled` trace. If an outcome was already known, cleanup preserves it. A killed process or sustained database outage can still leave an open trace. [Drained promotions](ci-cd.md#promote) reconcile eligible historical traces while the scheduler is stopped.
- Use `/sourcehealth` for active interruptions, cooldowns and review flags. Disabled sources are counted separately.
- Run `python -m news_agent.v2.health` for `collection_current`, `scheduler_current`, overdue issuer feeds and `history_warnings`. In `fast_collection_24h`, compare reported failed attempts with reported attempts. A single failed source makes a cycle partial. Empty cycles never advance the last successful poll.
- Run the [audit SQL](../scripts/audit-pipeline.sql) after upgrading. Look up public source IDs and sanitized incident events. Use cycle counters for totals because the per-source history is bounded. During a database outage, check scheduler logs as well.
- Preview [timestamp repairs](publication-time-repair.md) after migration. A recovered historical timestamp cannot trigger an alert. Downgrading 0013 drops incident history and pending cooldowns.

## Checks on December 25, 2026

### Access-denial replay

The original audit found 584 polls with paired failures between December 24 at
14:53 UTC and December 25 at 03:01 UTC. Both retired CFTC feeds last returned
403. The old counters could not identify each failing source. This simulation
assumes both feeds continued returning 403 at every probe, using the recorded
584 poll times and a five-minute first cooldown.

| Repeat delay | Requests to two denied feeds | Reduction | Tradeoff |
| --- | ---: | ---: | --- |
| Previous polling | 1,168 | — | Repeated access errors dominate the dashboard |
| 15 minutes | 98 | 91.6% | Chosen for research-enabled feeds to leave time inside the 30-minute alert window |
| 1 hour | 26 | 97.8% | Chosen for general feeds to limit load while allowing same-day recovery |
| 6 hours | 8 | 99.3% | Saves 18 more requests but can miss most of a trading session |

These are simulated attempts. They do not measure missed news or production
performance after release. Both CFTC sources remain retired.

### Public feed checks

| Check | Result |
| --- | --- |
| Public RSS, Mac | 29 of 34 returned entries. All five Nasdaq category feeds returned 403. |
| Same five feeds, VPS | All five had recent fast-poll successes by 09:52 UTC on the existing release. Keep them enabled. |
| Publication precision on the 29 readable feeds | 476 exact timestamps and 77 date-only items across 553 entries. The old parser produced 406 timestamps. H.15 adds 80 and USTR loses 10 assumed times. |
| Direct issuers, Mac | All nine produced three dated releases each. This checks parser compatibility, not completeness. |

## Next data pipeline experiments

Keep PostgreSQL for evidence and delivery state. Start with coverage and timing
before adding infrastructure. Use the [baseline audit](../reports/eval/data-infrastructure-20261225.md)
and run the following comparisons on fresh observations. Record the available
sample size and uncertainty without a fixed trial duration.

| Priority | Change to test | Decision metric |
| --- | --- | --- |
| Correctness | Reconcile the nine issuer feeds against dated press-room archives. Test a bounded catch-up after an outage when the three-item limit is reached. | Missing releases and corrections, wrong issuer matches and duplicate sends. Investigate every miss. |
| Latency | Record publication, first capture, decision and delivery separately. Test conditional requests and two-minute polling on two issuers. | Compare p50 and p95 at each step. Aim for capture p95 below five minutes without more throttling. |
| Source breadth | Use discovery gaps to choose five additional investor-relations feeds from the existing 100 companies. | New verified releases per 1,000 requests and companies with primary coverage. Keep discovery leads separate. |
| Storage | Measure weekly growth by table, cleanup duration and read latency after compaction. | Introduce a separate analytical archive only when retained data creates a measurable cost or latency problem. |
