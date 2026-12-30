# Replay dated issuer releases

Use this offline check for the [source and extraction scorecard](../../../../docs/discovery-evaluation.md#component-scorecard)
before evaluating theme discovery. It runs the existing rules on authorized local
text. It makes no network, model, database or Telegram calls.

From the repository root, run the synthetic controls with Python 3.12.

```bash
PYTHONPATH=src .venv/bin/python -m news_agent.evaluation.discovery.replay tests/evaluation/discovery/replay
```

| Cutoff (UTC) | Verified / published revisions | Missed reversals | Current reversals |
| --- | --- | --- | --- |
| May 10, 20:00 | 1 / 2 | 0 | 0 |
| May 12, 20:00 | 1 / 3 | 1 | 0 |
| May 13, 20:00 | 2 / 3 | 0 | 1 |

The withdrawal was observed May 12 and became usable May 13. At the final
cutoff, both extracted facts match, yet the imported shipment is still missing
from credited coverage. Median capture lag is 90 seconds over two releases,
while the slower one took 21 hours to become usable. These fictional controls
test the accounting only.

## Prepare a private pack

Use a new ignored folder such as `data/replay-dev/`. Keep the permitted text,
source permissions and labels private. Do not copy the synthetic policy to a
real source. Record the code revision, scope, review date, exclusions, source
outages and independent reviewer in the evaluation log. Group related issuers,
amendments and reprints before splitting development and later holdout periods.

1. Create [manifest.json](manifest.json) with `dataset` set to `development`
   or `holdout`, `reviewed_at`, increasing `cutoffs` and one reviewed
   [Policy](../../../../src/news_agent/discovery/coverage.py) per source.
   Use ISO timestamps with offsets. Cutoffs cannot follow review. Require
   issuer-bound primary sources, exact HTTPS hosts and allowed paths. Fetch,
   store, index and quote rights with a positive quote limit must cover the
   publication and recording and still be valid at execution. **Check current
   rights before every real run**, including historical reruns. The sealed
   manifest cannot detect later revocations. If rights change, stop using
   the old pack, remove unauthorized material and freeze a new comparison
   for all arms under the updated permissions. The synthetic clock stops at review.
2. Freeze [observations.jsonl](observations.jsonl) independently of the labels.
   Each line uses `source`, stable `provider_key`, positive integer `revision`,
   `url`, `published_at`, `observed_at`, `product` and `body`. Use one
   predeclared product per document. Optionally supply `issuer` as a cross-check.
   The first observation is the recorded capture time. Set `usable_at` when
   processing finished later. Mark imports with `imported: true` and headline
   leads with `headline: true`. Set `precision` to `day` for date-only
   publication or `published_at` to null for unknown times. Never backdate a
   newly retrieved archive. Imports, imprecise times, invalid chronology,
   reporting, headlines and disallowed sources appear only in exclusion counts.
3. Independently inventory **every** in-scope primary revision in
   [archive.jsonl](archive.jsonl), including misses. Record the same source,
   key and revision, the independently verified `published_at`, and optionally
   `facts`. Use exact action names from the [extractor](../../../../src/news_agent/discovery/extraction.py),
   uppercase periods such as `Q2 2026`, `FY 2026` or `FY2026`, and absolute
   decimal amounts with a currency when applicable. Unknown actions or malformed
   periods invalidate the pack.
   Review complete tuples, including cancellation, delay, withdrawal and correction.
   Use `[]` for a reviewed negative and omit `facts` for unknown labels.
   Omitting the whole archive in development allows a parser smoke test.
4. Seal both files before running the holdout. Record the lowercase SHA-256
   hashes of their exact bytes as `observations_sha256` and `archive_sha256`
   in the manifest. They are optional in development. Freeze the manifest
   separately. Digests detect changes but cannot prove independence or consent.

```bash
sha256sum data/replay-dev/{observations,archive}.jsonl
PYTHONPATH=src .venv/bin/python -m news_agent.evaluation.discovery.replay data/replay-dev > data/replay-dev/report.json
```

## Read the report

Each snapshot is cumulative. An eligible revision enters the denominator at
publication and can earn credit only after it is observed and usable.
`archive_policy_exclusions` counts published archive rows outside the permitted
interval or without current permission. These rows contribute no labels or
reversals. Eligible releases missed by the collector still count.

Repeated observations of the same key, URL, publication, product and text
count once. Use the earliest eligible capture and earliest usability separately,
even when a retry finishes before the initial fetch. Changed content requires
a new revision. Only the highest visible revision contributes to
`current_*` counts. Earlier revisions remain in historical scores. Later
corrections never rewrite earlier snapshots.

- `capture_recall` divides verified revisions by published archive revisions.
  Matching keys with disagreeing publication times earn no timing or fact credit.
  `lag_seconds_*` measures publication to capture and `usable_lag_seconds_*`
  measures publication to first usability. Both use verified revisions and
  nearest-rank p95. `by_primary` uses zero-based manifest policy positions.
- `fact_precision` divides exact tuple matches by predictions on reviewed
  revisions. `end_to_end_recall` divides matches by all expected facts, including
  missed releases. Count each occurrence once. `unlabelled_capture` counts
  captured revisions without a visible fact review. Missing denominators yield
  null. An incomplete archive or unreviewed reversals leave the gate inconclusive.
- Compare identical manifest and data hashes across code revisions. Investigate
  missed reversals, issuer mismatches and coverage gaps before expanding. This
  diagnostic does not measure independent event support across publishers,
  product discovery, field-level or citation accuracy, theme approval, delivery,
  or investment outcomes. Follow the [scorecard](../../../../docs/discovery-evaluation.md#scorecard)
  for those separate checks.

## Check collection before replay

On the machine with the existing SSH tunnel, verify that a read-only
connection already points to the intended V2 database. In a fresh shell with
that connection configured, run the [issuer audit](../../../../scripts/audit-issuer-capture.sql)
from the project root. Never put a password or connection string on the command
line. Stop if the tunnel, endpoint or read-only role cannot be confirmed.

```bash
psql -X -v ON_ERROR_STOP=1 -f scripts/audit-issuer-capture.sql
```

The script uses one read-only snapshot and rolls back. Share only the nine
issuer rows and total. It reads no article text, chat, user history or keys.
For the 30 days ending at `measured_utc`, interpret the columns as follows.

| Column | Meaning |
| --- | --- |
| `configured`, `recent_poll` | Fixed public issuer sources passing the collector configuration checks and those returning at least one item in the last two hours. Partial batches count. |
| `latest_poll_error` | Feeds with a current transport or evidence error. A feed can have both a recent poll and an error. |
| `pending_sweeps` | Feeds with unchecked detail pages deferred by the request limit at the last poll. These can be catching up on schedule. |
| `public_observations` | Public arrivals on those feeds. This includes rows rejected by the exclusion checks below. |
| `excluded_identity` | Identity, URL or scope mismatch. This check runs first. |
| `excluded_clock_or_import` | Explicit backfill, recovered or imprecise publication time, inconsistent timestamps, unknown history flags or missing source registration time. This check runs second. |
| `excluded_archive_or_pre_enrollment` | Remaining arrivals marked historical, or published/observed before the source row's `created_at`. These are archive arrivals, not evidence of slow live capture. The three exclusion groups do not overlap. |
| `originals`, `revisions` | Remaining post-enrollment first versions and later versions. An amendment may retain the original publication time. |
| `within_30m`, `within_30m_fraction`, `median_minutes`, `p95_minutes` | Count and share captured within 30 minutes, median and nearest-rank p95 from publication to observation, for post-enrollment originals only. The share and delays are null when the original count is zero. The total pools qualifying arrivals. |

Registration uses `sources.created_at`, not the first successful poll or a later
policy review. Registration does not prove the collector was continuously running.
Pauses after registration count toward lag until the collector flags a first
capture as historical (older than 72 hours). Check excluded counts and compare
against the independent archive to detect longer outages and missing releases.
The benchmark leaves stored observations and alert eligibility unchanged.

Investigate stale polls, rejected rows and low counts before deciding how
much history to replay. Thirty minutes is a diagnostic cutoff. Feed success
and low delay among observed releases cannot establish completeness. This
query does not check current usage rights, excerpt quality, processing time,
missed disclosures or discovery quality. For those, continue separately
with a reviewed archive and an isolated snapshot. Never point the replay
CLI or test suite at the tunnel.

## Use public V2 observations without writing a text export

For the nine [fixed V2 issuer feeds](../../../../src/news_agent/v2/feed_catalog.py),
run the same comparison **inside an isolated local PostgreSQL snapshot**.
Use only permission-reviewed public sources and their public observation rows.
The snapshot needs the V2 `sources` and `market_observations` columns.
Leave production, Telegram history, owner data, provider credentials and
backups on the VPS. This command never opens the application's database URL.
It requires a separate `DISCOVERY_REPLAY_DATABASE_URL` pointing to
`news_agent_discovery_replay` on loopback, with no query parameters.
The disposable suite also allows `news_agent_alert_tests`.

1. Freeze the observation window in the snapshot. Prepare a development
   manifest as above with the real CIK-based issuer ID, exact permitted
   path, and one currently authorized policy per participating issuer.
   Check for intervening revocations before every run. Predeclare one
   product. The adapter ignores any observations file and constructs records
   in memory. The 2,000-row limit fails the run without truncating the audit.
2. Use the original canonical release URL for the archive provider key.
   Independently verify each revision and publication time. The V2 adapter
   rejects a pack if an archive URL is outside the allowed issuer path or
   its publication predates source enrollment. Generic replay can use opaque
   keys and counts permission exclusions separately. Without this
   file the run measures observed timing and extraction activity only.
3. Run with a dedicated read-only connection configured outside Git.

```bash
PYTHONPATH=src .venv/bin/python -m news_agent.evaluation.discovery.v2_history \
  data/replay-dev --product optical
```

`v2_snapshot` gives the whole snapshot's median and nearest-rank p95 from
publication to **first capture of post-enrollment originals**, original and
revision counts, within-30-minute count/share, and exclusions. Identity failures,
`import_or_time`, and `archive_or_pre_enrollment` are separate non-overlapping
groups. Source enrollment uses the frozen `sources.created_at`; archive labels
before registration fail scope validation rather than becoming live capture
misses. With no qualifying originals the share and both lag percentiles stay null. Each cutoff
separately compares available excerpts to the archive, including later
revisions. A late revision can still correct a claim even when it is too old
for the urgent alert path. Historical imports, recovered dates and headlines
cannot earn credit. Missing or potentially clipped excerpts and title-only
withdrawals require revision review. Do not silently drop the problem row.
The adapter produces a deterministic digest for the in-memory observations
using the source order, URL, revision and selected product. Pin the snapshot,
product, code and input hashes independently for a holdout.

The V2 clock records observation. A retrospective extractor can run at that
cutoff for analysis. Actual processing completion, theme approval, sending and
investment lead time remain unknown. Usability lag stays null. The
[December 25 audit](../../../../reports/eval/data-infrastructure-20261225.md)
saw all nine issuers polled successfully and just one new original, captured
43.3 hours after publication under the previous audit definition. That historical
number did not exclude pre-registration publication; rerun the current audit
before interpreting it as live capture latency. Polling health alone cannot
establish discovery quality.

For an amendment, archive `published_at` must be the independently verified
release time **of that revision**. If the feed kept the original timestamp,
also record that older value as `retained_published_at` in the archive. This
checks the value seen in V2 while measuring lag from the actual amendment.
An observation before that amendment cannot earn credit. Never infer the
amendment date from its capture or the original publication. An unverified
amendment clock makes timing and completeness inconclusive.
