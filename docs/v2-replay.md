# Offline historical replay and alert-policy trials

These tools read a bounded JSON export and write local evaluation files. They do
not open the database, fetch prices, invoke a model, send Telegram messages or
change production policy. Use an authorized read-only export of existing records;
never fabricate historical availability from today's article update time.

```bash
PYTHONPATH=src python -m news_agent.v2.replay research-export.json replay-result.json \
  --audit blind-audit.json --audit-key private-audit-key.json --seed 42
PYTHONPATH=src python -m news_agent.v2.shadow private-trial.json private-trial-result.json
```

Keep private datasets, results, feedback and the unblinding key out of Git. Input
files are limited to 10 MB, 50,000 records and 500 explicitly ordered cutoffs.
Outputs overwrite only the paths explicitly supplied to the CLI.

## Research export

The JSON object's collections use the fields below. Every timestamp must include
a timezone. IDs must retain the same meaning across collections. Missing required
fields fail rather than acquiring historical defaults.

| Field | Record contract |
| --- | --- |
| `cutoffs` | Increasing unique ISO timestamp strings, including expected dates with missing data |
| `rosters` | `known_at`, `effective_at`, `members` containing `issuer_id`, `ticker`, `industry`; export activated roster versions only |
| `events` | `event_key`, positive `revision`, `known_at`, `published_at`, `observed_at`, `status`, `public`, `review_eligible`, `issuer_ids`, optional `historical_partial` and public `evidence` records |
| `assessments` | Exact `event_key` and `revision`, `assessed_at`, `status`, nullable `materiality` (0–3) and nullable `cost_usd`; export every request, including failures and unknown bills |
| `attention` | `issuer_id`, `known_at`, nonnegative recorded v1 `score` |
| `sessions` | Official regular-session calendar in order: unique `session`, `open_at`, `close_at` |
| `prices` | `issuer_id`, `session`, positive `open` and `close`, explicit `adjustment_basis` |
| `benchmark_issuer_id` | The identifier for the selected benchmark in the same price export |
| `labels` | One independent evaluation record per `event_key`: optional boolean `useful`, boolean `critical`, and `industry` |

The newest event revision that was published, observed and known by each cutoff
is used. Private and partial historical records are excluded and reported. Future
corrections appear only under `later_revisions`, never in the ranking inputs.
Retracted events stop contributing to later rankings and remain visible as
corrections. A recorded assessment must have existed by the cutoff for that exact
revision; unavailable judgments stay unscored. Replaying does not pay to fill gaps.

Compare v1 attention, distinct eligible-event count and maximum recorded
materiality on identical cutoffs and dated roster membership. The replay uses
only events explicitly marked `review_eligible: true` for ranking; this flag must
come from the verified source/event gate, not from a ticker mention. Critical
misses also consider labeled public events outside that restricted set and outside
the roster. A day with missing rankings or incomplete assessments is reported
separately and excluded from paired summaries. The first window is 24 hours;
subsequent windows start at the previous explicit cutoff.

Results include useful items in the first ten, independent critical misses by
industry, repeated event-reference fraction, observed request costs and unknown
cost counts. Paired summaries report per-day usefulness differences and their
standard error across days when at least two labeled days exist. A standard error
is descriptive and does not establish a release gate or independence of news days.
Observed research cost per useful item remains null when cost records are unknown.

The blind audit exports public evidence, company identity and rank under shuffled
A/B/C labels. It omits strategy names, numeric ranking scores, outcomes and
reviewer labels. Keep the separate key hidden until human review is complete.

## Outcome windows

Supply an authorized, consistently adjusted price history and an exchange session
calendar. Holidays and weekends are represented by absence from that calendar;
missing price rows are not silently substituted. Measure from the first regular
session open strictly after the cutoff to the close of session 1 and session 5.
For each window:

`relative return = (issuer close / issuer open - 1) - (benchmark close / benchmark open - 1)`

Both signed return and absolute magnitude are retained. Missing future sessions,
issuer/benchmark prices or inconsistent adjustment conventions produce explicit
gaps. Outcomes and independent labels are joined after ranking and cannot change
selection. These observations exclude the immediate gap before the next open;
they establish neither causality nor a trade's achievable performance. The tool
does not infer split adjustments, survivorship or delisting treatment; validate
those properties in the source export before drawing conclusions.

## Private shadow-policy trial

The trial JSON requires `policies.current` and `policies.proposed`, each with
`materiality_threshold` (0–3), `cooldown_minutes` (0–10080), and explicit boolean
`strict_sources`. Its `events` contain `event_key`, `revision`, `known_at`,
`decision_at`, `assessed_at`, `status`, `public`, `review_eligible`, `issuer_ids`,
nullable `materiality`, and optional independent `critical`/`useful` labels.
`decision_at` is the historical review cutoff; scores available later cannot be
used. Private or partial history is excluded. The deterministic trial applies
thresholds, the official-source gate, per-issuer cooldown and event deduplication,
then records `would_alert` or the reason for suppression. It does not recreate
every production delivery rule. Corrections need a separate notification policy.

Optional `deliveries` and `pilot_deliveries` contain `delivery_id`, `user_id`,
`chat_id`, `confirmed`, and `sent_at`. Corresponding `feedback` and
`pilot_feedback` contain those three identity fields plus `verified`,
`recorded_at`, and `label` (`useful`, `already_knew`, `irrelevant`). Export the
verification flag only after the production callback authorization check. The
trial accepts responses only for matching confirmed deliveries, rejects replies
predating delivery, and retains the latest valid response per identity.

Compare response coverage and usefulness among respondents for pilot and
post-launch groups. Silence is not a negative label. The two samples may differ
in audience and coverage, so their rates are descriptive. Results always set
`promotion_allowed: false`; live policy changes and recursive optimization remain
separate, future reviewed steps.

## Verification

`tests/unit/test_v2_replay.py` covers historical corrections, future-assessment
exclusion, holiday-aware session windows, paired gaps, duplicate prices, blinded
exports and authorized feedback with offline policy comparison. These synthetic
checks establish calculation behavior, not ranking quality on real news. Run the
reviewed chronological evaluation and independent miss audit on real authorized
exports before cutover; no live model-quality claim follows from this suite.
