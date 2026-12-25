# Publication time and historical repair

Publication dates have different precision across the configured feeds. Preserve
that precision in evidence and require a timestamp with a timezone for urgency.

## Verified source formats

The seven URLs below exactly match the default source pack. The public feed sample
was fetched on 25 December 2026 and parsed locally without database writes.

| Configured feed | Entries | Exact publication time | Calendar date only |
| --- | ---: | ---: | ---: |
| [Fed all releases](https://www.federalreserve.gov/feeds/press_all.xml) | 20 | 20 | 0 |
| [Fed monetary policy](https://www.federalreserve.gov/feeds/press_monetary.xml) | 15 | 15 | 0 |
| [Fed speeches](https://www.federalreserve.gov/feeds/speeches.xml) | 15 | 15 | 0 |
| [Fed H.15](https://www.federalreserve.gov/feeds/h15.xml) | 80 | 80 | 0 |
| [BIS releases](https://www.bis.org/doclist/all_pressrels.rss) | 7 | 0 | 7 |
| [BIS speeches](https://www.bis.org/doclist/cbspeeches.rss) | 50 | 0 | 50 |
| [BIS statistics](https://www.bis.org/doclist/all_statistics.rss) | 10 | 0 | 10 |

H.15 uses `dc:date` for its announcement timestamp. Feedparser normalizes this
element to `updated`, which caused the missing publication time. The
[RSS-CB paper by Federal Reserve authors](https://doi.org/10.23106/dcmi.952109792)
defines `dc:date` as the announcement date and distinguishes it from event
occurrence time. The parser reads that original XML element only for the reviewed
H.15 URL, requires an explicit timezone and records `publication_time_source` as
`dc:date`. All 80 sampled entries have distinct URLs and URL/time pairs. Conflicting
times for a repeated URL remain unresolved.

BIS supplies `cb:publicationDate` as a calendar date. Its `dc:date` values are all
midnight in the sampled entries. The parser preserves the explicit calendar date
as `publication_date` with `publication_time_precision=date`. These entries remain
ineligible for immediate alerts. The 41 BIS gaps in the earlier production audit
can gain date metadata while their exact publication time remains unknown.

Standard RSS/Atom publication fields continue to supply exact times when present.
Calendar dates, timezone-free times and ordinary edit timestamps cannot establish
urgency. HTTP-200 error pages and malformed empty feeds now fail collection.

## Repair existing articles

Normal polling preserves immutable observations and appends changed evidence.
Old H.15 entries can fall outside the configured age filter, so an explicit repair
can enrich existing records from the four reviewed feeds.

Preview up to 100 existing public articles in the application environment.

```bash
python -m news_agent.ingestion.publication_repair --limit 100
```

Apply the same checks and append historical evidence revisions.

```bash
python -m news_agent.ingestion.publication_repair --limit 100 --apply
```

The command respects source cooldowns, fetches outside database locks, rechecks
source ownership/configuration and locks current articles before writing. It
requires exact URL, title and body matches, skips repeated feed URLs and leaves
unmatched records unchanged. It preserves author/ticker metadata and marks repairs
historical so they cannot enter paid alert intake. Repeating it adds no revisions
for already repaired records. The maximum batch is 1,000 articles. No messages,
memories, private feeds, article text or response bodies appear in its output.

In a read-only check on December 25, all 61 records from the original audit
matched current public items on feed URL, article URL, title and body. The
20 H.15 matches had precise times. The 41 BIS matches had dates only.
This was an aggregate comparison. No production evidence was changed.
The command checks all eligible articles in its batch, including any outside the
original audit window. A later run can find fewer matches as publishers rotate feeds.

## Verification

Parser tests cover H.15 provenance, conflicting timestamps, independent edits,
BIS precision, missing timezones, HTTP-200 error pages and empty feeds. The
disposable PostgreSQL regression verifies preview-only behavior, cooldown,
metadata preservation, immutable history, ineligible repairs and idempotency.
