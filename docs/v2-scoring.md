# V2 research scoring and frozen reports

The scheduler owns `ResearchScoringService.process_once()` and
`publish_projection()`. Readers consume completed `ProjectionRun.payload` and
`RunItem.payload`; they never start model requests. V1 remains available during
this opt-in pilot. [The reviewed scoring design](../reports/hello-stock-scoring.html)
explains the intended ranking and [the migration plan](../reports/hello-stock-migration.html)
contains the release gates.

## Before enabling

Apply the additive v2 migration and activate a validated custom top-500 roster.
Configure official sources explicitly with `research_enabled: true` and a
`research_review_kind` from the table. A breaking-news category alone does not
qualify. Enable `RESEARCH_DECISIONS_ENABLED` only with a positive
`RESEARCH_MONTHLY_BUDGET_USD`; the per-request reservation floor is
`RESEARCH_REQUEST_RESERVE_USD` (default $0.05). The existing OpenAI credential is
used only by the scheduler's provider client.

| Kind | Exact official feed | Eligible event |
| --- | --- | --- |
| `sec_8k` | `https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K` | Direct roster issuer, verified accession and filing item 1.01, 1.03 or 2.02 |
| `sec_suspensions` | `https://www.sec.gov/enforcement-litigation/trading-suspensions/rss` | Direct roster issuer with verified suspension release ID |
| `fed_policy` | `https://www.federalreserve.gov/feeds/press_monetary.xml` | Monetary-policy statement |
| `bls_cpi` | `https://www.bls.gov/feed/cpi.rss` | Official CPI release |
| `bls_jobs` | `https://www.bls.gov/feed/empsit.rss` | Official employment release |

Eligibility rejects private sources, mismatched origins, missing facts, unknown
or future publication/observation timestamps, and backfilled partial history.
Missing SEC filing items remain unscored. Eligibility uses direct issuer evidence
on the qualifying observation; theme exposure cannot qualify a filing. Mixed
source events send at most three qualifying evidence excerpts, each capped at
2,000 characters. Other evidence remains available for retrieval.

`article_review_eligibility()` exposes the same local gate for legacy Article
alert intake. The caller supplies verified direct issuer IDs and the current
universe. `MARKET_ALERT_STRICT_SOURCES` controls that integration separately;
research scoring does not turn on urgent delivery.

## Cost, cache and failure behavior

Each immutable event revision, exact input digest, provider, model and prompt
version identifies one assessment. A transaction locks the event and research
monthly budget, reserves a conservative request amount, and commits before the
network call. Actual usage settles into `ResearchBudget` under purpose
`research`, independently of alert-delivery spending.

Completed assessments are reused. Failed, unresolved or interrupted requests are
never retried automatically. Unknown provider outcomes retain their reservation,
including across month boundaries, and are never assigned a made-up zero cost.
The operator-only `reconcile_assessment()` requires verified settled cost, request
ID and a note, records accounting, and leaves the event unscored. It does not
issue a new request. Provider charges above an estimate are recorded in full and
prevent further requests once the remaining budget is insufficient.

A batch visits at most 20 unprocessed event revisions by default (maximum 100).
Local exclusions are persisted so unsupported news cannot starve subsequent
batches. Changing source policy does not automatically replay excluded revisions;
explicit assessment can reconsider eligibility without bypassing the paid cache.
Unresolved claims require inspection; no lease expiry silently releases money.

## Materiality and publication

Validated probabilities for levels 0–3 produce `sum(level * probability)`.
This is research materiality, not a forecast return or a trading recommendation.
Provider delivery decisions are ignored. A company's priority is its highest
active directly attributed event score since the prior completed report, with
independent-source count and recency breaking ties. The first report uses a
24-hour window and flags the missing previous baseline.

Industry breadth counts distinct checked issuers scoring at least 2 divided by
all checked issuers, including quiet companies. Comparisons require complete
coverage and at least five checked issuers. All five required feeds must have
succeeded within two hours of the cutoff; missing feeds, unfinished eligible
assessments and macro assessments create coverage gaps. Up to three companies
are shown per industry. Corrections and retractions remain explicit events.

Publication uses a repeatable-read transaction and a unique cutoff/version/prior
run key. Retrying or racing publication returns the existing completed run.
Later evidence, corrections and assessments cannot mutate that report. Payloads
preserve evidence IDs, exact URLs, source origins and timestamps; link status is
`unverified` unless a separate check establishes availability. Readers must also
enforce current source access when serving a historical snapshot after revocation.

Approved themes have current/prior seven-day distinct event counts. Growth stays
null with an explicit historical-coverage gap until trustworthy historical feed
coverage exists. Inferred company exposures are separately labeled and cited;
they never raise a company's event score. No vector writes or model requests
occur during publication.

## Validation and pilot limits

`tests/unit/test_v2_scoring.py` covers five-feed gates, materiality validation,
reservations, disabled behavior and industry aggregation. The disposable-database
suite in `tests/regression/test_v2_scoring_postgres.py` exercises concurrent budget
claims, unknown-cost reconciliation, cache reuse and immutable concurrent
publication. It requires the same explicitly named localhost test database as
the existing alert-storage suite.

Offline checks do not establish model calibration, endpoint availability, source
coverage or deployment readiness. Compare blinded rankings and critical misses
on common replay dates before changing Telegram's report. Historical source
coverage and verified links remain explicit gaps in this pilot.
