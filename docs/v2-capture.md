# V2 change capture and discovery

After the additive v2 schema migration, enable `CHANGE_CAPTURE_ENABLED=true` to
capture immutable observation revisions alongside existing article writes. Both the
bulk/manual refresh graph and fast collector use this path. The default remains off.

Each source/provider item has a stable key, content fingerprint, revision, UTC
publication/observation times, raw date strings when available, public source identity,
and evidence text. Atom IDs survive link changes. Invalid/missing publication dates
remain missing and cannot become eligible scoring evidence. Article corrections append
observations and event revisions. Prior evidence remains inspectable. A filing accession
or publisher release ID takes precedence over the fallback text identity. Within one
event, identical titles and bodies after case and whitespace normalization count once
for support. Each source keeps its citation. Distinct release IDs and merely similar
stories stay separate. New long observations store a locally computed content hash
before truncation. Matching prefixes of older truncated excerpts cannot prove equality.

The [Census economic indicators feed](https://www.census.gov/economic-indicators/indicator.xml)
publishes several indicators on one page. For this public RSS feed only, group revisions
by the feed's indicator ID. Keep the original page as the citation and count Census as
one publisher. Missing or invalid IDs and unresolved revisions of the same indicator
block the poll's success marker. Other valid indicators can still be stored.

Company relationships require explicit company names, configured aliases, or `$TICKER`
mentions from the dated active universe. Semantic similarity does not attach companies.
Private sources and credential-bearing article URLs are excluded. Backfill evidence is
marked partial and must not be used as complete historical scoring data.

An Atom update timestamp is kept separately and cannot establish publication.
A live issuer release may receive additional revisions after 72 hours. A late edit
stays visible without becoming fresh paid evidence. Releases first seen outside the
window remain archival. Missing page text, page errors and exhausted extraction limits
leave issuer coverage incomplete, record the missed count and withhold the capture
watermark. The next issuer poll retries within the same bounds. An archive audit is
still needed if the item disappears from the feed before recovery.

## Collection and recovery

Source success watermarks commit with captured observations. Failed transactions leave
no success watermark, so the next fetch can retry idempotently. Provider host request
slots are reserved through PostgreSQL advisory locks and `source_cursors`; all SEC hosts
share one bucket. Source config `provider_min_interval_seconds` defaults to one second,
with a 0.2-second SEC minimum and a 0.1-second minimum elsewhere. These are request-start
limits. [Source cooldowns](collection-reliability.md) persist across restarts and
respect provider `Retry-After` deadlines. Provider redirects are not separately metered.
For publisher calendar dates and exact H.15 timestamps, see
[publication time and historical repair](publication-time-repair.md).

Run one bounded backfill batch with no provider or model calls:

```bash
PYTHONPATH=src python -m news_agent.v2.capture --batch-size 250
```

The first invocation freezes an article-ID high watermark. Repeat until `complete` is
true. Progress and observations commit together. Existing captured items are reused;
missing sources/private rows are skipped. Only recoverable current article revisions are
backfilled; lost revisions are never reconstructed. Historical observation time is the
backfill time, so historical queries cannot see knowledge recovered later.
Imports create evidence only. A matching article revision and model can reuse a
valid stored vector. Unchanged repolls do not create events. Live corrections
can produce new events. Scoring and publication exclude historical imports.

## Discovery and search

`THEME_DISCOVERY_MODE=observe` enables a bounded review queue. Sources must also opt into
`config.discovery_enabled=true` to retain up to five deterministically uncertain items
per collection run. Explicitly rejected items remain excluded.

At capture, [story grouping](../src/news_agent/v2/discovery.py) checks new
receipts against up to 1,000 recent anchors within 36 hours. RSS uses the
publication time. GDELT uses observation time within one registry scope.
The two collections never supply matches for each other. Exact copies need a
body. A title alone can group a narrow set of guidance, dividend or buyback
leads when the registered company and ordered, quantified claim agree after
normalization. A different amount, sign, period or correction stays separate.
Syndicated headlines can also share a display group when the claim and excerpt
match after removing a recognized station, publisher or matching domain credit.
Unknown suffixes stay in the claim or prevent grouping.
The stored `story_root_id` and `story_match` describe display groups only.
An exact Telegram reference still resolves its own authorized receipt.

The [lead screen](../src/news_agent/v2/pool.py) removes incidental companies before
ranking. It recognizes business changes across languages. Repeated outage notices
with the same issuer and set of at least two registered services share a reading
slot for six hours. This rule never writes a story root. Revisions, figures and
recognized status changes keep separate slots.

### Headline reading queue

Inspect the latest 50 selected links with
`python -m news_agent.v2.headlines --reading-queue`. This reads the current
registry and public source, excludes withdrawals and superseded rows, and
opens no URLs. It leaves Telegram B/B2 ordering, reports and alerts unchanged.

Each new attributed lead gets a deterministic fallback in
`market_observations.metadata_json.opening`. This includes
revisions. Skip grouped copies and share reading slots across polls for 36
hours or six hours for repeated service outages. With paid review enabled,
the separate `headline_review` task checks outstanding leads every minute.
It processes the current 36-hour window from the approved start time. It
sends only the guarded title, GDELT credit and ticker hints. Even a local
reject goes to Decisions. A valid probability replaces the fallback at a
0.50 cutoff. A refusal, malformed answer or unknown charge keeps the local
result. No automatic paid retries. Unknown charges block further provider work
until reconciled. A withdrawal or registry change during a call invalidates
its result. The ledger still counts the cost.

**Operator setup.** Leave `HEADLINE_REVIEW_LAUNCH_JSON` empty for local-only
operation. To launch, configure the scheduler with `CHANGE_CAPTURE_ENABLED=true`,
a provider key and a reviewed [HeadlineLaunch](../src/news_agent/v2/headline_review.py)
JSON object. Set `approved`, the exact database name, active `scope_id`,
`monthly_usd` matching any other discovery launch, and a timezone-aware
`pricing_expires` for the reviewed [Decisions rates](https://developers.openai.com/api/docs/guides/decisions).
The nested [policy](../src/news_agent/discovery/coverage.py) must cover the
[GDELT Article List](https://data.gdeltproject.org/gdeltv3/gal/feed.rss),
[dataset terms](https://gdeltproject.org/about.html), publisher, host, path,
validity dates, allowed fetch, storage, quotation and model use and a quote
limit of at most 220 characters sent. Use a valid start time at rollout to
avoid historical spending. The shared production ceiling is $5 per UTC month.
Optional work stops at 80% of the authorized amount. Inspect `headline_review`
traces and the reading queue after the next poll. To roll back, clear the
launch value and restart the scheduler. Existing scores remain auditable.

### Selective article reading

The optional `article_reading` worker checks two inputs once per minute.
It processes up to 100 recent official releases from the registry using
already captured text. It checks the issuing company, feed identity,
permitted URL and current revision within 72 hours. This path uses no model,
does not copy the excerpt and grants no new alert or theme authority.

For GDELT it takes at most five selected links from the last 36 hours,
newest first, one per host.
It skips grouped copies, withdrawals, replaced revisions and stale registry
matches. When paid headline review is configured, a provisional local score
waits for the review outcome. A recorded fallback can proceed after a failed
review. An explicit denial or valid score below 0.50 blocks reading.

| Step | Check | Result |
| --- | --- | --- |
| Access | Exact approved HTTPS host and path, public address, robots rules and shared host pacing. No redirects or login. | Leave the headline intact on failure. |
| Match | Title similarity at least 0.72, three paragraphs and 500 characters, one timezone-aware publication time within three days before observation. Structured dates must identify the matching article. | Discard restricted, ambiguous, oversized or mismatched pages. Exclude related stories and block quotes. |
| Extract | Match a named company and an explicit action in the same sentence. Require a participant to match a headline ticker through the registry. | Keep separate actions with one-based paragraph references. Abstain on unclear claims. |
| Inspect | Recheck scope, revision, publisher rights and quotation limit. | Return private `reported_unverified` candidates and permitted whole paragraphs. No issuer votes, ranking changes, Telegram sends or alerts. |

**Activation.** Apply migration `0025_article_readings` and keep
`CHANGE_CAPTURE_ENABLED=true`. Leave `ARTICLE_READING_LAUNCH_JSON` empty to
disable both paths. The [launch contract](../src/news_agent/v2/article_reading.py)
requires `approved=true`, the exact `database`, current GDELT `scope_id` and
non-overlapping reviewed `publishers`. Use `publishers: []` for issuer-only
processing. Get the scope with
`SELECT cursor->>'scope_id' FROM source_cursors WHERE source_identity='gdelt:discovery'`.
Each [policy](../src/news_agent/discovery/coverage.py) needs `source`, `publisher`,
`host`, slash-terminated `path`, `rights_ref`, timezone-aware `valid_from` and
`expires`, `uses` and `quote_limit`. Start at rollout to exclude older leads.
Require `fetch` and `store` for reading, plus `quote` with a positive character
limit for inspection. GDELT permissions cover only the feed.

Leave `decisions` absent for local extraction. Optional model assistance
also requires publisher `model` permission, a key and a nested `decisions`
object with `approved=true`, matching `monthly_usd` and future `pricing_expires`.
At most one call covers the first five permitted paragraphs of a publisher
page. For several supported events it can move one to the front. If the
local extractor abstains, it can vote on up to eight grounded alternatives.
Each must match a headline company, action and exact passage. Keep only the
strongest vote at or above 0.85. No viable claim means no call. Invalid
answers preserve local results. The shared monthly ledger and 80% cutoff
apply. Unknown charges block new calls.

**Event groups.** Use `python -m news_agent.v2.headlines --event-groups` for
a private view of eligible receipts. Publishers also need `index` permission.
Group matching parties and actions only with an identical normalized passage
of at least 64 characters, or matching single-company earnings metric,
period, currency and normalized amount. Different amounts for the same basis
remain separate and show `conflict`. `issuing_tickers` identifies who actually
issued a release. Each source keeps its own status, URL, revision and citations.
Rebuild on read so a superseded or disabled source loses support immediately.
These groups have no path to rankings, theme approval or Telegram delivery.

**Verification and rollback.** Restart the scheduler and inspect
`article_reading` counts. Run `python -m news_agent.v2.headlines --article-events`
with the same settings to see recent cited events without network calls.
Failed downloads record a reason only. A claim interrupted for five minutes
can be reclaimed. Successful reads store at most 12 normalized paragraphs,
a body hash, publication and retrieval times and the extraction result in
`article_readings`. Only `reported-events-v2` receipts are shown. Earlier
experimental receipts age out without a repeat download or model charge.
Cleanup removes rows at the earlier of grant expiry and
`ARTICLE_RETENTION_DAYS`. Clear the launch value and restart to stop reading
and hide results. Keep the table for cleanup. Downgrading drops its receipts.

### Candidate discovery

The hourly [candidate worker](../src/news_agent/v2/theme_candidates.py) reuses these groups.

1. Take up to 1,000 current public observations published and seen in the last 48 hours.
   Exclude disabled sources, withdrawals, backfills, repaired dates and partial history.
2. Group exact full-text copies. Rank possible rewrites by English headline terms, local
   TF-IDF cosine similarity over up to 160 body or headline terms and available same-model pgvector
   neighbors. Common boilerplate is dropped from large batches. Reciprocal-rank fusion
   selects up to ten prior originals to check. Only explicit financial aliases are normalized.
3. Require a matching full-body and editorial title variant or a supported same-issuer,
   same-publisher rewrite, compatible context and publication times within 36 hours.
   Use the narrow headline exceptions above for display. A truncated prefix or vector
   similarity alone cannot merge stories. Keep every source row.
4. Find repeated two-word phrases or a configured sector with a shared business action.
   Require three distinct hosts, headlines and content witnesses. Skip known labels and
   write up to 20 new private candidates with evidence IDs. This limit applies to review
   work only. Neither `observe` nor `publish` promotes them or queues messages.

Scheduler traces include observation, vector, shortlisted pair, copy and new candidate counts.
Zero new candidates can be a successful run. These news hosts never count as the three
independent issuers required by [automatic approval](discovery-data-design.md#prepared-automatic-approval).
Setting `THEME_DISCOVERY_MODE=off` pauses new candidate writes and preserves existing rows.

Hybrid retrieval combines PostgreSQL lexical ranking with optional pgvector cosine
ranking through reciprocal-rank fusion. It only reads current-as-of-cutoff revisions
from enabled global public sources, with publication and observation times before the
cutoff. Issuer filters require explicit evidence links known by that time. Vectors must
have 1,536 finite values, be nonzero, match the requested embedding model and have been
attached by the cutoff. Missing/invalid query vectors use lexical retrieval. Existing
article embedding calls attach vectors to the matching captured article revision; this
adds no model call. Samples without stored embeddings still participate in local grouping.

No autonomous theme promotion, semantic clustering, provider page/body enrichment,
recursive improvement, or investment-performance claims are implemented in this slice.

## Operator review

- `python -m news_agent.v2.theme_review list` shows the latest version of each topic.
- `python -m news_agent.v2.theme_review search QUERY` searches visible evidence.
  Add `--seed OBSERVATION_ID` to fuse a matching stored vector without a model call.
- `python -m news_agent.v2.theme_review approve THEME_ID VERSION OBSERVATION_IDS...`
  creates a new reviewed version. Optional `--exposure OBSERVATION=ISSUER`
  binds inferred exposure to the cited observation and a current roster member.

Approval replaces the evidence set. Each selected observation must support a
different, active, current event. Disabled sources and historical imports cannot
qualify. Changes are versioned, and a stale review fails. Growth compares two
seven-day windows only with continuous compatible coverage and a nonzero baseline.
