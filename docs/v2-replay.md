# Replay and evaluation

[Architecture](architecture.md) · [Roster](v2-data.md) · [Scoring](v2-scoring.md) ·
[Feedback](v2-feedback.md)

## Flow

```mermaid
flowchart LR
    Runs[Completed dated snapshots] --> Access[Current public-evidence access check]
    Access --> Export[Read-only export and coverage gaps]
    Companion[Authorized prices, calendar and independent labels] --> Export
    Export --> Replay[Chronological replay]
    Replay --> Audit[Blinded evidence review]
    Replay --> Metrics[Usefulness, misses, outcomes and observed cost]
    Audit --> Decision[Human release decision]
    Metrics --> Decision
```

## Export recorded research

[replay_export.py](../src/news_agent/v2/replay_export.py) opens a repeatable-read,
read-only database transaction and selects at most 500 completed snapshots in the
requested interval. It checks current public provenance through `_permitted` and
withholds revoked snapshots. The roster must have been effective, imported and
activated by each cutoff.

```bash
python -m news_agent.v2.replay_export research-export.json \
  --start "$START_UTC" --end "$END_UTC" --companion outcomes.json
python -m news_agent.v2.replay research-export.json replay-result.json \
  --audit blind-audit.json --audit-key private-audit-key.json
```

The companion file is optional. It may supply only `sessions`, `prices`, `labels`,
`attention`, and `benchmark_issuer_id`. It cannot replace events, rosters or
assessments. Export files use mode `0600` and exclusive creation. Keep all datasets,
feedback, results and the unblinding key outside Git.

The exporter requires an explicit stored `review_eligible` boolean. It never
reconstructs historical eligibility from today's source settings. Snapshot fields
`assessment_known_at` and `assessment_cost_usd` preserve the assessment record.
Missing metadata creates a gap, and unknown cost remains null. Event, observation,
publication and assessment knowledge cannot occur after the snapshot cutoff.
Conflicting copies of one revision retain the first snapshot and report the conflict.

## Dataset contract

All timestamps require timezones. Replay input is bounded to 10 MB, 50,000 records
and 500 unique, increasing cutoffs.

| Collection | Required data |
| --- | --- |
| `cutoffs` | Ordered decision timestamps |
| `snapshots` | Run ID, window start, cutoff, list and score versions, coverage and exact event revision, eligibility and assessment references |
| `rosters` | `known_at`, `effective_at`, members with `issuer_id`, `ticker`, `industry` |
| `events` | Stable key and revision, knowledge/publication/observation times, status, public access, recorded eligibility, issuer IDs and evidence |
| `assessments` | Exact event key/revision, assessment time/status, nullable materiality and cost |
| `attention` | Issuer, knowledge time and recorded legacy score |
| `sessions` | Ordered regular-session dates, opening and closing times |
| `prices` | Issuer, session, positive open/close and explicit adjustment basis |
| `labels` | Event key, revision (default 1), optional cutoff, independent usefulness/critical flags and industry |
| `benchmark_issuer_id` | Benchmark identity in the price export |

Replay uses the latest completed run at each exported cutoff. It preserves the
frozen event and assessment membership, including absence, and the actual window
start. A revoked snapshot stays unavailable. Legacy datasets without `snapshots`
use a rolling 24 hours at each cutoff. Observed cost uses consecutive cutoff
intervals to avoid counting an assessment twice. Withdrawal and legacy retraction
records suppress earlier versions. A cutoff-specific label overrides the matching
revision label. Critical misses are null on incomplete reviews, with known misses
and reviewed/expected counts reported separately.

The export includes `export_gaps`. With no completed runs it emits a gap report;
there is no replayable dataset yet. Missing observations, assessment metadata,
prices, labels and attention are never filled with synthetic values.

## Interpretation and limits

Replay compares recorded attention, distinct eligible-event count and maximum
recorded materiality on common cutoffs and dated membership. Later corrections
cannot enter an earlier ranking. Private records and partial backfill are excluded.
Outcome prices and independent labels are joined after selection.

The default depth is two companies in each of up to five featured industries.
Each company earns credit only for its first displayed event. A repeated event
uses a slot and earns no second usefulness credit. Extra market updates, withdrawal
notices and delivery receipts have separate audits. The `published` method reads
the frozen company slots. It does not prove delivery. Other strategies compare
eligible alternatives within those industries. Legacy data without a display
uses alphabetical industry order. Blinded lists omit strategy names, numeric
scores, outcomes and labels. Keep the key hidden until review ends.

## Prospective audit

Use a private directory with `umask 077`. Supply a frozen schedule as a JSON
object containing a `cutoffs` array of timezone-aware timestamps. For an archived
period, choose the expected snapshots before inspecting outcomes. New research
evaluation uses the [discovery scorecard](discovery-evaluation.md), with no
scheduled snapshot or fixed-session trial requirement.
Missing timestamps stay visible. Do not round to the nearest successful snapshot.

~~~bash
python -m news_agent.v2.replay research-export.json replay-result.json \
  --schedule schedule.json --strategies published evidence distinct_events \
  --audit blind.json --audit-key private-key.json --review-pool all-active.json
~~~

| Method | Ranking input |
| --- | --- |
| `published` | Frozen primary event per company, including unassessed fallbacks |
| `evidence` | Independent qualifying origins for that issuer, then recency |
| `distinct_events` | Count of distinct eligible events with the best supported event displayed |
| `attention` | Dated legacy attention from a companion file |
| `recorded_materiality` | Maximum eligible recorded expected level |
| `upper_probability` | Maximum P(2) + P(3) from the same stored distributions |

The original three-method comparison remains the default. Choose the methods
explicitly for a free audit. Missing paid or attention records block only
comparisons that require them. The audit pool includes active changes outside all
lists. Label those independently by event key, revision and cutoff. Only reviewed
booleans belong in the companion. Re-run on the identical export and schedule.

Schema 3 reports precision at one, precision for full pairs and binary normalized
discounted cumulative gain at two. This last measure discounts the second slot
by 1/log2(3). It requires competing issuers, two displayed slots, complete
usefulness labels in the eligible pool and at least one relevant item. Its ideal
list allows one credit per distinct issuer and event. Check the denominators
alongside the means. `paired_summary` uses common cutoffs. Historic field names
ending in `days` count cutoffs, so only a daily schedule represents days.
`all_cutoffs` includes abstentions, missing sessions and observed critical misses
even when an alternative had no ranking. Missing labels leave full miss counts
unknown. Incomplete source coverage excludes a cutoff from the paired comparison.

Returns use the first regular-session open strictly after the cutoff and the close
of session one or five, less the benchmark return over the same window. Missing
sessions, prices or consistent adjustments create gaps. The calculation excludes
movement before that opening price and does not establish causality or achievable
investment returns. Validate split, survivorship and delisting treatment upstream.

Completed snapshots alone omit failed requests and unpublished events. Their export
cannot establish total provider spend or a complete critical-miss rate. It also
cannot infer expected dates with no snapshot. Complete these audits from independently
reviewed records and explicit expected cutoffs before a release decision. The replay
engine does not automatically turn `export_gaps` into a release gate.

## Alert-policy comparison

```bash
python -m news_agent.v2.shadow private-policy.json private-policy-result.json
```

The evaluator compares `policies.current` and `policies.proposed`, each with a materiality
threshold, cooldown and strict-source flag. Dated event records include decision and
assessment times, revision, eligibility, issuer IDs and optional independent labels.
It simulates source gating, thresholds, cooldown and deduplication. Production
quiet-hours, every delivery rule and correction policy require separate checks.

Optional `deliveries` and `feedback` records supply the `post_launch` feedback
summary. Match delivery, user, chat and timestamps. No response remains unlabeled.
Results always set `promotion_allowed=false`; the comparison cannot change production settings.

## Validation

Offline tests cover current revocation, chronology, metadata gaps, price windows,
blinded exports and authorized feedback. Real-data usefulness, judge calibration,
critical misses and production delivery require the [ongoing evaluation and release
checks](discovery-evaluation.md). There is no fixed-session trial requirement.
No export, replay or policy comparison issues model calls or sends Telegram messages.
