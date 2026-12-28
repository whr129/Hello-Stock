# Hello Stock discovery · offline verification

**[Review PR #54](https://github.com/whr129/Hello-Stock/pull/54) · Hold release.**
[Product scope](../../docs/opportunity-discovery.md) · [Engineering decisions](../../docs/discovery-engineering.md) · [Frozen fixtures](../../tests/evaluation/discovery/optical/manifest.json) · [Commit sequence](https://github.com/whr129/Hello-Stock/pull/54/commits)

**Decision for the investor.** Keep V2 running. The prototype can take a
request without a ticker, identify a supplier from a recorded theme, show the supporting
disclosure and revisit the original evidence after a withdrawal. In the fictional
case below that would put the supplier on the research agenda on May 10 and
remove the idea on May 12. Earlier discovery, usefulness, time savings, lower
cost and outperformance remain unmeasured. Keep deterministic ranking B as the
fallback. There is no evidence to change the current alert policy.

**Engineering decision.** Review these dependent changes together. Use Python
3.12.14 and PostgreSQL 16 with pgvector 1.0.0. No merge, deployment, staging,
new bot, transport, live financial data, private records, paid calls or infrastructure
changes. All local database checks used disposable services. Measurements below
come from automated checks, invented disclosures, local vectors and simulated
receipts. The only GitHub writes are the review branch and PR. New discovery
defaults to off. No source has been admitted to production.

## Before and after

| Check | Merged main cbb552c | Implementation 44b882a |
| --- | --- | --- |
| Local pytest | 888 passed, 1 skipped in 86.76 s | 1,026 passed, 1 skipped in 148.60 s |
| GitHub PR CI | [#53](https://github.com/whr129/Hello-Stock/actions/runs/52287376353/job/161702137033) · 888 passed, 1 skipped | [1,026 passed, 1 skipped in 67.27 s](https://github.com/whr129/Hello-Stock/actions/runs/52292750326/job/161720067707) |
| Deterministic V2 replies | 13/13 | 13/13, same case digest, no judge |
| Frozen six-company order | Sealed in 202b962 | Same serialized ranking, checked by [regression](../../tests/unit/test_discovery_freeze.py) |
| Legacy adversarial evaluator | Deliberate misses, blocked | Identical report by byte comparison, blocked |
| Discovery catalog | Design only | Seven reads restricted by five views, five skill plans exercised |
| Migration | 0013_source_poll_health | 0017_discovery_assessments, one head, no pending schema diff |

Both [PR](https://github.com/whr129/Hello-Stock/actions/runs/52292750326) and
[push](https://github.com/whr129/Hello-Stock/actions/runs/52292743850) workflows passed.
PR jobs passed 3/3 including Ruff and the checked-in container build. Local
Ruff, git diff --check and the offline image verification also passed.
The local suite ran alongside the image build. Elapsed times are wall time
for the checks and do not measure product latency.
The only skipped test is the opt-in external source validation. Database tests
ran. The first implementation review, 344618a, had 994 passes and one skip
[locally in 98.47 s and in CI in 63.39 s](https://github.com/whr129/Hello-Stock/actions/runs/52290870289/job/161713843496).
The added cases below are regression coverage. A higher test count says nothing
about real-world investment quality.

## Architecture and review map

~~~mermaid
flowchart LR
  R[Dated roster and source rights] --> W[Article revisions and cited passages]
  W --> E[Commercial events and corrections]
  W -. diagnostic only .-> D[Text and vector candidate matching]
  E --> P[Recorded proposal plus independence checks]
  P --> V[Recorded Decisions vote]
  V --> T[Approved or suspended theme]
  E -->|Withdrawal| T
  T --> H[Restricted views and current rights]
  E --> H
  H --> M[Seven pinned MCP reads]
  M --> B[Five report skills and B shortlist]
  B --> C[Optional recorded C selection]
  C --> F[Checked selection or B fallback]
  B --> F
  F --> I[Private previews and simulated receipts]
  A[Frozen synthetic approval cohort] --> O[30 / 90 / 180 day outcomes]
  O --> Q[Weekly and monthly previews]
  Q --> I
  L[Existing V2 scheduler] --> S[Existing reports and replies]
  L --> U[Independent urgent alerts]
~~~

| Step | Commits | Demonstrated offline | Remaining before cutover |
| --- | --- | --- | --- |
| R0 Baseline | 202b962 | Sealed V2 replies, ranking, optical pack and six-company control. Scheduler, CLI, Telegram, MCP, replay and exports depend on legacy projections or pinned history. | Maintain older IDs and replies. Continue testing alert latency under matched load. |
| R1 Coverage | 2dd7060, b5cb89d | Versioned eligibility, host/path and use rights, share aliases, roster intervals, pgvector storage. | Independent issuer census and source rights. |
| R2 Capture | e27b1a3, 344618a | Local extraction, revisions, reprints, correction locks, archive comparison and restartable legacy import. | Full feed adapters, complex documents, ambiguous corrections, true issuer inventory. |
| R3 Derivation | d96ac43, 6857cf4 | Four matching arms, capped reservations, recorded proposals and votes, competitor veto and owner locks. | D runs in shadow. Live generation, cross-publisher identities, paid worker, durable writer handoff and calibration remain disabled. |
| R4 Read and report | 1a34e81, 1b27a89, f72e4ec, c26541e, 1b23387, 44b882a | Read-only catalog, pinned pages, cutoff and rights checks, corrections and complete-interval industry ranking. | Wider history, full milestone and indirect exposure paths, stale source policy and production CLI/agent enrollment. |
| R5 Selection | ef95248, c354d29 | Packaged skills, restricted harness, deterministic B, simulated C and fallback. | Blind evaluation with actual model outputs and ratings. |
| R6 P1 comparisons | 5ad3a4f, 998a9fb, aa3ac82 | Passage retrieval, peer context, seven explanations, three product substitutions. | Independent no-hint generalization, matched effort and token study. |
| R7 Delivery | bc9f621, ef95248, aa3ac82 | Private approval controls, receipt recovery and weekly/month-end previews. | Human review and channel-specific opt-in. |
| R8 Retirement rehearsal | 5adb215 | Scoring-only branch, local mode checks, explicit dated V2 archive reads. Existing scheduler still publishes. | Database writer fence, operator drain and restart proof, cutover authorization. |

The implementation separates capture from reads. V2 remains the actual bot.
The preview factory can mount /discovery/mcp beside /mcp with separate bearer
credentials. It starts no listener. DISCOVERY_MODE defaults to off and
V2_THEME_READS_ENABLED is unset. The switches guard compatibility and opt-in
capture. They do not turn the production stack into a discovery service.
No grants, automatic backfill or live schedule were installed. Existing 0013
tables stay intact. The paired evaluation, lifecycle tests and independent
outcome cohort are separate inputs. No real provider is emulated as a measurement.

## Walkthrough and source gap report

[Optical data](../../tests/evaluation/discovery/optical/optical.json) · [Replay](../../tests/regression/test_discovery_walkthrough_postgres.py) · [Capture tests](../../tests/regression/test_discovery_capture_postgres.py)

Twelve fictional US operating companies span Nasdaq and NYSE. SIMA makes
modules, SIMB supplies equipment and SIMC is a seller. SIMB.A counts once with
SIMB. Only A, B and C have simulated primary rights. D through L lack primary
rights. A failed interval for C leaves two checked issuers. The separate
100-name membership simulation exercises 9 verified + 91 discovery-only and
10 + 90 after a promotion. No test membership earns a ranking bonus.

| Virtual 2026 cutoff | Two-company or adverse branch | Independent third issuer branch |
| --- | --- | --- |
| May 6 | A ships optical modules. One issuer. Hold, no vote or notice. | Same. |
| May 9 | B reports $12m in production orders. The separate $3m trial control is incomparable. Two issuers. Hold. | Same. |
| May 10 | A shared order with C fails independence. A refused vote also holds. | C commissions volume testing. Three separate commitments plus a recorded high vote approve one theme. B ranks first. |
| May 12 | Affected order loses support. No prior approval to announce. | B withdraws the figure. Suspend, cancel the pending positive, lead with the correction and retain A. The historical B quote carries a superseded warning. |

**Illustrative Codex Finance handoff, May 10.** Look into the repeatability of
SIMB’s Q2 equipment orders. The [original synthetic passages](../../tests/evaluation/discovery/optical/optical.json)
are A1, B1 and C1. They support volume testing activity. They establish neither
a specific customer contract nor recognized revenue, segment share, valuation
or a growth rate. Check fulfillment and returns before treating the order as
recurring. As of May 12 the order figure was withdrawn. Reopen B1 at the
original cutoff for audit only. Revocation withholds even that passage.

**Coverage priorities.** Seek primary disclosures from a buyer, upstream test
supplier, infrastructure provider, module maker and alternate seller, in that
order. These are missing roles. Zero new endpoints were independently verified.
For every candidate, record the issuer, original URL, permitted uses, publication
precision, update history, archive reconciliation and expected incremental
coverage before admission. Keep secondary evidence attributed separately.
A headline cannot supply a primary vote.

The frozen import example contains five public revisions. One was admitted and
four excluded or unresolved through access, issuer, length or time checks.
The private row never entered the manifest. The test rolls back a batch, resumes,
repeats the sealed manifest, catches a tail and checks a modified revision.
Imports neither appear in current evidence nor generate approval pings. An
unavailable inventory remains unverified. A later successful poll cannot fill an
earlier failed interval unless the missing period was actually covered.

## Evaluation evidence

### Matching and retrieval

[Matching packet](../../tests/unit/test_discovery_derivation_benchmark.py) · [P1 queries](../../tests/unit/test_discovery_retrieval.py)

Fourteen labelled synthetic pairs have seven matches and seven negatives,
with 12 distractors each. Four direct matches are included in end-to-end counts
and excluded from candidate recall. Same labels, K = 10 and fixture vectors.
Both Python and PostgreSQL returned the counts below. Times are one local
PostgreSQL run per arm, 14 queries each. One vector was missing in C and D.

| Dedup method | True / false / missed matches | Retrieval hits @10 | Median / p95 ms |
| --- | --- | --- | --- |
| A · direct and V2 keys | 4 / 0 / 3 | 0/3 | 0.073 / 0.313 |
| B · text | 6 / 0 / 1 | 2/3 | 2.244 / 49.989 |
| C · cosine | 6 / 0 / 1 | 2/3 | 7.903 / 10.295 |
| D · fusion | 7 / 0 / 0 | 3/3 | 6.719 / 11.428 |

A is the direct-match control for this packet. Ten copies stay one event.
A second order survives even with an identical vector. D finds one more
positive than text here. Keep D diagnostic until validated across reporting
origins, unseen later event families and measured alert load.

The P1 comparison asks a different question. Eight synthetic queries used 24
eligible passages apiece, with vectors for 22. The budget was five passages.
Challenge recovery includes required contrary passages. All quotations and
vectors were hand-authored for development.

| Passage method | Query hits | Citations recovered | Challenges | Returned |
| --- | --- | --- | --- | --- |
| Text | 6/8 | 9/12 | 2/3 | 16 |
| Vector | 6/8 | 10/12 | 3/3 | 17 |
| Fusion | 8/8 | 12/12 | 3/3 | 22 |

~~~text
Cited facts recovered at five             one block = one citation
Text       █████████░░░   9/12
Vector     ██████████░░  10/12
Fusion     ████████████  12/12
~~~

Fusion returned six more passages than text. Test real input sizes and review
time before making any token or cost claim. Current MCP topic search remains
lexical. Neither the fixture vectors nor the passage comparison authorize spending.

### Selection and product decisions

[Real report runner with recorded selections](../../tests/unit/test_discovery_reports.py) · [Reader and explanations](../../tests/regression/test_discovery_reader_postgres.py)

| Recorded comparison | B | C | Evidence to keep C |
| --- | --- | --- | --- |
| Daily nDCG at two | 0.387 | 1.000 | One informative pair only |
| Weekly useful share at five | 4/5 | 5/5 | One informative pair only |
| Useful shortlist recovery, each task | 9/10 | 9/10 | Same 11 eligible cases, one useful miss |
| Corrections, each task | 1/1 | 1/1 | Required even outside rank |
| Corrupt or failed selection controls | Fixed fallback | 8/8 per task return identical B | Includes false citations, changed figures, timeout and budget |

Daily nDCG gives more credit to the first slot relative to the ideal eligible
ordering. Weekly share counts useful slots out of five. Recorded C is a constructed
choice. Require 20 informative daily pairs or 10 weekly pairs, at least 10
independent blocks per skill and a gain of at least 0.05 with the entire 95%
interval above zero. Keep B until the grounding, cost and correction checks
also pass. These arms are unrelated to matching B/C or release gates B/C.

- **Industry.** Three synthetic assessments were 0, 3 and 2. Two issuers
  had no developments. The measured fraction is 2/5 = 40%. Missing assessments,
  incomplete ranges and later scores under an earlier pin withhold the ranking.
- **Theme.** At May 6 only one of three verified issuers had a poll.
  A later coverage repair yields two participating issuers vs one in the prior
  week over the same three covered companies. The earlier pin retains unknown
  momentum. Do not interpret enrollment or an outage as growth.
- **Explanation.** B leads the first omitted company on disclosed commitment.
  The supplier role and three independent confirmations have citations.
  Novelty, momentum, materiality, attention and contradictory evidence are unknown
  in that sparse example. No composite or valuation score is inferred.
- **Attention.** In a separate five-peer case four analysts vs a median of
  nine and ten reports vs six give conflicting measures. No combined label.
  Stale, split-affected and thin groups retain missingness.

### Access, agents and private previews

[Parity and page tests](../../tests/regression/test_discovery_parity_postgres.py) · [Image smoke test](../../tests/evaluation/discovery/test_image_smoke.py) · [Delivery cases](../../tests/unit/test_discovery_reports_delivery.py)

| Operation | Sample and result |
| --- | --- |
| Catalog isolation | Five legacy and seven discovery tools. Wrong/missing token and disallowed origin rejected. An application role or a new private-receipt grant denies even a pinned request. |
| Empty vs unrelated archive | Seven handlers against local and export reads, plus five skill paths, repeated after inserting an unrelated report. Matching authorized results, references and pins within each request. |
| Handler latency | 14 in-process SDK calls, median 13.93 ms and nearest-rank p95 62.55 ms. No network transit. |
| Full-page latency | 20 reads of 20 rows after 24 same-day orders. Median 20.92 ms and p95 38.03 ms. Remaining four rows recovered without overlap. |
| Image smoke | 5 requested plans plus 2 scheduled plans passed in 13 authenticated in-process MCP calls with networking disabled. |
| Product substitutions | Switchgear, compression and filtration passed without ticker arguments. Product and mechanism were supplied during setup. Zero blind-discovery credit. |
| Approval burst | 20 distinct preview intents and 20 duplicate attempts. One cancellation and one permission loss leave 18 simulated confirmations. Four corrections lead the review. |
| Delivery continuity | Seven synthetic weekly receipts attach one closed-month section. Quiet days and overlapping Monday summaries suppressed. Unknown transport outcome waits for reconciliation. Concurrent claims yield one attempt. |
| Owner controls | Private sender, chat, confirmed message and revision required. Revert survives pause/resume and renaming. Restore requires current support, fresh vote and owner action. |

The small page timing is below the proposed two-second local target. Server load,
a full 149-issuer roster, the projected 500-issuer stress case, matched urgent
alert delay, RAM, disk growth and recovery lag remain unverified. Readers bound
wide scans at 2,000 rows and can return a gap. Exact citation lookup is separately
filtered. No external Codex access was enabled.

### Deliberate failures on the frozen adversarial pack

[Independent scoring inputs](../../tests/evaluation/discovery/README.md) · [Evaluator](../../src/news_agent/evaluation/discovery/)

| Recorded controls | What the evaluator caught on both revisions |
| --- | --- |
| Themes, n = 7 | 5/6 proposals correct. Only 2/6 approvals correct, four false, 2/4 eligible found, 1/1 required suspensions missed. Approval precision 33.3%, Wilson 95% interval 9.7–70.0%. |
| Daily, n = 4 | 3 informative, recall 5/6. B 0.673 vs C 0.544 nDCG at two. One invalid C case. |
| Weekly, n = 2 | Recall 5/5. B and C each 4/10 useful slots. One C failure. |
| MCP, n = 9 | 8/9 pass. Drift across pins is critical. |
| Agent, n = 9 | 7/9 pass. One unsupported claim and one missed correction. The single fabricated judge agreement check exposed a false accept. |

**Expected outcome is block.** The same deliberately faulty observations were
scored before and after, independently of the new runner. These errors are
deliberately injected. No live judge was run.

### Outcomes and monitoring

[Outcome evaluator](../../src/news_agent/evaluation/discovery/outcomes.py) · [Preview generator](../../src/news_agent/evaluation/discovery/monitoring.py)

Six fictional first approvals as of January 5, 2026 in a separate synthetic clock.
Each horizon starts with the original basket. Pending cases have not reached
the cutoff. Unscored directions and missing price data stay out of hit rates.
Business evidence and market direction have different denominators.

| Horizon | Measured / pending / unscored / gap | Direction hits | vs sector | vs market | Sector vs market | Business confirmed / contradicted / unresolved / pending |
| --- | --- | --- | --- | --- | --- | --- |
| 30 days | 3 / 1 / 1 / 1 | 2/3 | 2/3 | 2/3 | 2/3 | 1 / 0 / 4 / 1 |
| 90 days | 2 / 3 / 1 / 0 | 2/2 | 2/2 | 2/2 | 1/2 | 2 / 0 / 0 / 4 |
| 180 days | 1 / 4 / 1 / 0 | 1/1 | 1/1 | 1/1 | 1/1 | 0 / 1 / 0 / 5 |

| Direction-adjusted excess in percentage points | Sector mean / median | Broad market mean / median |
| --- | --- | --- |
| 30 days | 3.67 / 1.00 | 4.33 / 3.00 |
| 90 days | 7.50 / 7.50 | 7.50 / 7.50 |
| 180 days | 1.00 / 1.00 | 3.00 / 3.00 |

~~~text
Outcome maturity       M measured   P pending   U unscored   G gap
 30 days                M M M P U G
 90 days                M M P P P U
180 days                M P P P P U
~~~

Only one dependent block per horizon. No confidence interval or investment
conclusion follows. At 180 days the single market hit accompanies a contradicted
business thesis. Track both. An exact offset of +10% and −10% originally
left a floating-point residue. The tie control now counts zero direction hits.

<details>
<summary>Weekly and monthly Telegram previews from the synthetic runner</summary>

The closed-month panel contains only December maturities. It differs from the
whole-cohort table above. No Telegram messages were sent.

~~~text
Review · 2025-12-29 to 2026-01-04 NY
Expected 5 · failed 0 · coverage gaps 0
Eligible 2 · approved 1 · missed 1
Withdrawn 0 · unrated 1
Main miss at grouping
Median detection lag 10.0 min
Repeats 0
Fallbacks 1
Approvals vs prior week +1

Outcomes · 2025-12 · direction-adjusted hits
30d · measured 1/3 · gaps 1 · unscored 1
Direction 0/1 · vs sector 0/1 · vs market 0/1 · sector vs market 1/1
Business confirmed 0 · contradicted 0 · unresolved 3
90d · measured 1/1 · gaps 0 · unscored 0
Direction 1/1 · vs sector 1/1 · vs market 1/1 · sector vs market 0/1
Business confirmed 1 · contradicted 0 · unresolved 0
180d · measured 1/1 · gaps 0 · unscored 0
Direction 1/1 · vs sector 1/1 · vs market 1/1 · sector vs market 1/1
Business confirmed 0 · contradicted 1 · unresolved 0
~~~

</details>

## Costs, recovery and release decision

- **Spend in this run** — zero paid model, embedding, Decisions, judge or data
  requests. $0 in provider fees. The remaining shared allowance was unverified.
  The $10 evaluation ceiling is cumulative. The $5 UTC monthly ceiling applies
  to new discovery generation only after launch approval. Neither is a forecast.
  Infrastructure allocation, investor minutes and future real API usage are
  unknown. No cost per useful idea can be computed.
- **Budget rehearsal** — [disposable ledger tests](../../tests/regression/test_discovery_derivation_postgres.py)
  cover reservation contention, uncertain settlement and month rollover. Hold
  optional work at 80% of the authorized allowance. An ambiguous charge blocks
  further reservations until reconciled. These records cannot authorize paid calls.
- **Recovery** — upgraded an empty instance, tested downgrade through 0006
  in the suite and independently seeded a 0013 database with a V2 report and
  observation. Restored a custom dump to a separate empty database. Verified
  version, pgvector extension, report ID 1, observation reference 1, synthetic
  passage and 1,536 dimensions. Repeated 0013 → 0017 → 0013 → 0017 with no
  differences in that sample and no Alembic schema drift. Only the test
  database was downgraded. These downgrades remove discovery tables. Keep
  deployed rollback separate and preserve existing evidence and receipts.
  The production policy remains VPS-only backups with an isolated restore.
- **Failures fixed** — mismatched first-page pin binding, lost supersession
  warnings, future-poll leakage and missing alias lookup. Four additional
  failing tests reproduced duplicate approval after a rename, a rename after
  owner veto, quote-limit reduction on a passage and an unresolved amendment being
  counted as support. All four now pass. The replay conservatively holds a
  second name for the same product pending a reviewed split. Incomplete coverage
  suppresses routine picks while preserving an authorized reversal.
- **Environment** — the unmodified local Docker build rejected the package
  certificate. A temporary build file mounted the host CA bundle during pip
  installation with TLS verification enabled. GitHub CI separately built the
  checked-in Dockerfile. No CA file, secrets, traces, dump or transcripts were
  added to the repository.

| Gate | Decision | What would change it |
| --- | --- | --- |
| Frozen V2, local schema, restore and CI | **Pass** in isolated checks | Re-run after further changes. |
| A · walkthrough | **Core scenarios pass, full gate pending** | Independent source map, anonymous replay, cited indirect exposure, end-to-end correction audit, role review and load tests. |
| Duplicates and approval quality | **Hold** | Unseen family comparison, zero unsafe publications and lost reversals, at least 30 positive automatic decisions with ≥95% adjudicated precision plus 30 distinct negatives. |
| Deliberately faulty scorecard | **Fail as designed** | Remain blocked when given those observations. Use independent clean observations to assess an implementation. |
| B · optical | **Pending** | 20 actual US trading sessions at 18:00 New York, independent miss census, ≥60% useful, <10% repeats, ≥95% supported material claims and zero unresolved critical failures. |
| C · expansion | **Pending** | Repeat for grid and energy, then a fresh 20-session no-hint trial with an unseen field and a supported indirect beneficiary. |
| D · P1 | **Inconclusive** | Five independent matched comparisons. Confirm retrieval, peer labels, decision explanations, research time and notification quality with owner review. |
| E · delivery | **Blocked** | Earlier gates, 20 baseline trading days, four weeks of paired rankings, seven reviewed previews, independent miss review, reconciled sends, access and explicit channel opt-in. |
| Live judges and outcomes | **Pending separately** | Authorized provider ledger and blinded labels, actual elapsed horizons, reviewed prices, exits, disclosures and independent cohorts. |
| R8 · legacy retirement | **Blocked** | Database ownership fence, operational proof under both writer versions, compatible exact replies and separate release approval. |

### Resume in order

1. **R2–R3.** Start from the [capture tests](../../tests/regression/test_discovery_capture_postgres.py).
   Replace the caller-supplied inventory and same-source comparison with
   approved archives and independently labelled cross-source examples.
   Verify correction behavior across issuers and evidence gaps. Keep the
   held-out period sealed. No new feed or paid call until rights and balances
   are known.
2. **R3–R4.** Finish the durable single-writer lease, checkpoint recovery,
   proposal adapter, inspected indirect paths and bounded historical queries.
   Audit access, freshness, latency, lock contention, restore and existing alert
   timing under matched workloads. Preserve the V2 route.
3. **R5–R8.** Run independent model, judge and owner trials only within their
   allowances. Record expected sessions including failures, missing ratings,
   interruptions, tokens and actual bills. Keep all delivery and retirement
   controls off until each separate gate passes.

## Reproduction

Use a fresh checkout with no private environment files and Python 3.12.
Commands use local disposable CI credentials. The suite and the recovery
rehearsal change test data. Never point them at an existing service.

<details>
<summary>Baseline, focused checks, final suite and previews</summary>

~~~bash
git fetch origin main
git merge-base --is-ancestor cbb552c064bc09320566c02d85677d1be633b805 origin/main
git worktree add --detach /tmp/hs-baseline cbb552c
mkdir -p /tmp/hs-run
python3.12 -m venv .venv
export PATH="$PWD/.venv/bin:$PATH"
python -m pip install -e ".[dev]"
docker run --rm -d --name hs-discovery-test -e POSTGRES_DB=news_agent_alert_tests \
  -e POSTGRES_USER=news_agent -e POSTGRES_PASSWORD=news_agent \
  -p 127.0.0.1:55432:5432 pgvector/pgvector:pg16
until docker exec hs-discovery-test pg_isready -U news_agent; do sleep 1; done
export PYTHONPATH=src OPENAI_API_KEY= TELEGRAM_BOT_TOKEN= LIVE_SOURCE_VALIDATION=0
export DATABASE_URL=postgresql+asyncpg://news_agent:news_agent@localhost:55432/news_agent_alert_tests
export NEWS_AGENT_TEST_DATABASE_URL=$DATABASE_URL
(
  cd /tmp/hs-baseline
  python -m alembic upgrade head
  python -m alembic check
  python -m news_agent.evaluation.v2_replies --output /tmp/hs-run/before.json
  python -m news_agent.evaluation.discovery > /tmp/hs-run/scorer-before
  python -m pytest -q
)
python -m alembic upgrade head
python -m alembic check
python -m pytest -qs tests/regression/test_discovery* tests/unit/test_discovery*
python -m pytest -qs tests/regression/test_discovery_parity_postgres.py \
  tests/unit/test_discovery_reports.py tests/evaluation/discovery/test_image_smoke.py
python -m pytest -q -rs
ruff check .
git diff --check cbb552c..HEAD
python -m news_agent.evaluation.v2_replies --output /tmp/hs-run/final.json
python -m news_agent.evaluation.discovery > /tmp/hs-run/scorer-final
diff -u /tmp/hs-run/scorer-{before,final}
python -m news_agent.evaluation.discovery.monitoring --synthetic
~~~

</details>

<details>
<summary>Independent PostgreSQL dump, restore, downgrade and re-upgrade</summary>

~~~bash
docker exec hs-discovery-test createdb -U news_agent discovery_migration_test
(
export DATABASE_URL=${DATABASE_URL%/*}/discovery_migration_test
python -m alembic upgrade head
set -eu
test "${DATABASE_URL##*/}" = discovery_migration_test
db() { docker exec -i hs-discovery-test psql -X -v ON_ERROR_STOP=1 -At -U news_agent -d "$1"; }
snapshot() {
  db "$1" <<'SQL'
SELECT version_num FROM alembic_version;
SELECT extversion FROM pg_extension WHERE extname='vector';
SELECT 'V2',p.id,p.payload,m.id,m.excerpt,vector_dims(m.embedding)
FROM projection_runs p JOIN market_observations m ON m.id=(p.payload->>'ref')::int
WHERE p.list_version='synthetic';
SQL
}
python -m alembic downgrade 0013_source_poll_health
db discovery_migration_test <<'SQL'
INSERT INTO universe_versions(list_version,effective_at,source,currency,fingerprint)
VALUES('synthetic',now(),'offline','USD','test') ON CONFLICT DO NOTHING;
WITH saved AS (
INSERT INTO market_observations(source_identity,provider_key,revision,fingerprint,article_revision,title,
 excerpt,observed_at,origin,public,eligible,metadata_json,embedding)
SELECT 'A','test',1,'test',1,'Synthetic','May 6 shipment',now(),'a.invalid',true,true,'{}',
array_fill(1::real,ARRAY[1536])::vector WHERE NOT EXISTS (SELECT FROM market_observations)
RETURNING id)
INSERT INTO projection_runs(cutoff,list_version,score_version,status,coverage,payload)
SELECT now(),'synthetic','v2','complete','{}',jsonb_build_object('ref',id) FROM saved;
SQL
snapshot discovery_migration_test > /tmp/hs-run/pre
cat /tmp/hs-run/pre
grep -q 'May 6 shipment|1536' /tmp/hs-run/pre
docker exec hs-discovery-test pg_dump -Fc -U news_agent discovery_migration_test > /tmp/hs-run/pre.dump
sha256sum /tmp/hs-run/pre.dump
restore=hs_restore_$$
docker exec hs-discovery-test createdb -U news_agent "$restore"
docker exec -i hs-discovery-test pg_restore --exit-on-error --single-transaction -U news_agent -d "$restore" < /tmp/hs-run/pre.dump
snapshot "$restore" > /tmp/hs-run/check-restore
diff -u /tmp/hs-run/pre /tmp/hs-run/check-restore
for change in upgrade downgrade upgrade; do
  if test "$change" = upgrade; then
    python -m alembic upgrade head
    python -m alembic check
  else
    python -m alembic downgrade 0013_source_poll_health
  fi
  snapshot discovery_migration_test > /tmp/hs-run/step
  cat /tmp/hs-run/step
  diff -u <(tail -n+2 /tmp/hs-run/pre) <(tail -n+2 /tmp/hs-run/step)
done
python -m alembic heads
echo 'Restore and rollback verified'
)
~~~

</details>

<details>
<summary>Image checks and cleanup</summary>

~~~bash
docker build -t hs-discovery:offline .
# If this host's package CA is missing inside the builder, use the same CA as the host.
sed -e 's|^RUN pip install --upgrade pip|RUN --mount=type=secret,id=publicca,required=true export PIP_CERT=/run/secrets/publicca \&\& pip install --upgrade pip|' Dockerfile > /tmp/hs-run/Containerfile
docker build --secret id=publicca,src=/etc/ssl/certs/ca-certificates.crt \
  -t hs-discovery:offline -f /tmp/hs-run/Containerfile .
docker run --rm --network none hs-discovery:offline python -m news_agent.discovery.skills
docker run -i --rm --network none hs-discovery:offline python - < tests/evaluation/discovery/test_image_smoke.py
docker stop hs-discovery-test
git worktree remove /tmp/hs-baseline
~~~

</details>

Implementation checks above use [44b882a](https://github.com/whr129/Hello-Stock/commit/44b882a9104ba38c730fc872c595ced40943fe79).
The subsequent report and roadmap links are documentation only. See [current PR checks](https://github.com/whr129/Hello-Stock/pull/54/checks)
for the documentation head.
