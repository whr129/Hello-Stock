# Discovery offline controls · December 29, 2026

**Deterministic reply, report-skill, deduplication and retrieval checks pass.** The adversarial recordings correctly produce blocking or inconclusive screens. These results support further isolated evaluation. Live discovery quality remains unmeasured.

The run used Python 3.12.0 at commit `7ca016939e5bbeca04d34ba1aa4327897bd87ade`. The evaluated files had no local diff. All inputs were checked-in synthetic fixtures. No database, network, Telegram, embedding or Decisions calls ran. Actual provider spend was **$0**. Production verification is outside this report.

The [pgvector regression](../../tests/unit/test_discovery_derivation_benchmark.py) also passed in a separate disposable PostgreSQL run. That check exercises the database search path on fixtures. It does not measure production-scale latency.

## Executed checks

| Check | Result | Interpretation |
| --- | --- | --- |
| Discovery recording scorer | All five sections scored · all show blockers | Expected failures deliberately included in the fixtures |
| Dated evidence replay | Three cutoffs scored | Separates publication, capture and usability |
| Trial scorer with pinned manifest | Inconclusive | Missing sessions, unsupported claims and unknown charges remain visible |
| Deterministic V2 replies | **13/13 passed** | In-process MCP handlers and fake Telegram transport · judge not run |
| Deduplication, report skills and V2 reply unit tests | **34 passed, 1 skipped** | PostgreSQL benchmark deliberately skipped without a test database |
| Retrieval unit tests | **24 passed** | Exact citations, corrections, permissions and packet limits |
| Combined focused unit checks | **58 passed, 1 skipped** | Not the full repository suite |

Report-skill checks cover all five requested skills and both scheduled report variants. Their expected paths contain 13 tool calls across those seven plans. Checks include read-only capability enforcement, stable read pins, correction-first output, pagination, partial results and B fallback. External MCP clients and autonomous models were outside this run.

## Deduplication and evidence retrieval

Deduplication ran the Python backend over **14 labelled queries** covering seven positive links, four distinct events and three unresolved cases. Two positive links are updates. Three queries require candidate retrieval. The fixtures supply synthetic vectors. No embedding provider ran.

| Dedup method | Correct positive links | Candidate hits | False merges | Missed updates | Relationship errors |
| --- | ---: | ---: | ---: | ---: | ---: |
| A · Existing identity/rewrite baseline | 4/7 | 0/3 | 0 | 0/2 | 6/14 |
| B · Text candidates | 6/7 | 2/3 | 0 | 0/2 | 1/14 |
| C · Vector candidates | 6/7 | 2/3 | 0 | 0/2 | 1/14 |
| D · Hybrid candidates | **7/7** | **3/3** | **0** | **0/2** | **0/14** |

All four arms preserved the two updates. D recovered the paraphrase and missing-vector control. Zero false merges on this small constructed sample is not a real-world precision guarantee. The Python backend does not measure PostgreSQL indexing or query plans.

The separate retrieval pack contains **27 passages, eight queries and 12 required citations**, with a maximum of five returned passages per query.

| Retrieval | Queries with a hit | Required citations recovered | Fully supported queries | Opposing citations recovered | Total passages returned |
| --- | ---: | ---: | ---: | ---: | ---: |
| Text | 6/8 | 9/12 | 6/8 | 2/3 | 16 |
| Vector | 6/8 | 10/12 | 6/8 | 3/3 | 17 |
| Hybrid | **8/8** | **12/12** | **8/8** | **3/3** | 22 |

### Required-citation recall

```text
Text    █████████░░░  9/12   75.0%
Vector  ██████████░░ 10/12   83.3%
Hybrid  ████████████ 12/12  100.0%
```

Each block represents one required citation. All methods shared the same passage ceiling. Hybrid returned more text. The next comparison fixes packet size.

| Packet ceiling | Text citations | Vector citations | Hybrid citations | Queries with incomplete opposing evidence |
| --- | ---: | ---: | ---: | ---: |
| 768 bytes | 3/4 | 4/4 | 4/4 | 0/3 for each method |
| 512 bytes | 2/4 | 3/4 | 3/4 | 1/3 for each method |

Keep explicit truncation and missing-context indicators. These controls do not justify dropping contrary evidence to make a report shorter.

## Dated replay and time to usable evidence

The supplied archive labels three revisions across the full replay. Each cutoff uses only revisions published by that cutoff.

| Cutoff, UTC | Verified / published revisions | Correct / predicted facts | Correct / expected facts | Missed / required reversals |
| --- | ---: | ---: | ---: | ---: |
| May 10, 2026, 20:00 | 1/2 | 1/1 | 1/2 | 0/0 |
| May 12, 2026, 20:00 | 1/3 | 1/1 | 1/3 | 1/1 |
| May 13, 2026, 20:00 | 2/3 | 2/2 | 2/3 | 0/1 |

At the final cutoff, capture lag is median **90 seconds**, p95 **120 seconds**, over two credited revisions. Usable-evidence lag is median **37,830 seconds** (10h 30m 30s), p95 **75,600 seconds** (21h), over the same two revisions. The withdrawal is captured before it becomes usable. One imported revision remains excluded from credited coverage. Perfect precision among two extracted facts does not imply complete evidence capture.

## Adversarial scoring and ranking B versus C

These are intentionally flawed recorded outputs. The scorer does not run a model or the production application. Ranking letters B/C are independent of deduplication method letters.

| Section | Denominator and measured result | Screen |
| --- | --- | --- |
| Theme discovery | Seven cases · 2/6 approvals correct · 2/4 eligible mechanisms approved · 1/1 required suspension missed | Block automatic approval |
| Daily ranking | Four cases · B useful slots 4/8, C 3/8 · B nDCG@2 0.673, C 0.544 across three eligible quality cases · one invalid C case | Investigate invalid ranking or correction |
| Weekly ranking | Two cases · B useful slots 4/10, C 4/10 · one invalid C case | Investigate invalid ranking or correction |
| MCP traces | 8/9 passed across seven tools · one critical pin/path failure | Block and review failed traces |
| Agent traces | 7/9 passed across five skills · 7/8 material claims supported · one of three required corrections missed | Block and review failed traces |

The paired comparison covers **two daily cases in two blocks** and **one weekly case in one block**. Neither has a computable 95% interval. Retain ranking B. One synthetic judge record falsely accepts a deliberately bad trace. No live judge ran.

## Synthetic trial accounting

The pinned manifest describes 20 scheduled sessions. The observations are synthetic. No prospective sessions ran.

| Measure | Observed | Product target or interpretation |
| --- | ---: | --- |
| Complete sessions | 17/20 | One missing, one failed, one incomplete |
| Verified quiet sessions | 13/13 declared | Quiet sessions remain valid observations |
| Verified surfaced developments | 3/6 eligible | Three eligible developments unverified |
| Useful discoveries / displayed slots | 1/5 = 20% | Target at least 60% |
| Repeated slots | 1/5 = 20% | Target below 10% |
| Supported material claims | 9/10 = 90% | Target at least 95% |
| Missed reversals | 1/1 | Must be resolved before advancement |
| Unrated first appearances | 1/4 | Missing owner feedback remains visible |
| Unknown-cost sessions | 2/20 | Total cost and cost per useful discovery unknown |
| Unknown-effort sessions | 1/20 | Recorded review time is incomplete |

The fictional records include $0.18 in provider charges, $0.38 in other costs and 76 minutes of review. The trial screen remains **inconclusive**.

## Reproduction

Run from the repository root. Leave live flags off and the database test URL unset. The commands print aggregates. The PostgreSQL check should skip in this offline run.

```bash
export PYTHONPATH=src
export PYTHONDONTWRITEBYTECODE=1
.venv/bin/python -m news_agent.evaluation.discovery --json
.venv/bin/python -m news_agent.evaluation.discovery.replay tests/evaluation/discovery/replay
.venv/bin/python -m news_agent.evaluation.discovery.pilot tests/evaluation/discovery/pilot \
  --manifest-sha256 3deb2c0312ea8a21b9e594b444c71dfc251a09c2f59e415b0d897f3779718706
.venv/bin/python -m news_agent.evaluation.v2_replies
.venv/bin/pytest -p no:cacheprovider -qs \
  tests/unit/test_discovery_derivation_benchmark.py \
  tests/unit/test_discovery_reports.py tests/unit/test_v2_replies.py
.venv/bin/pytest -p no:cacheprovider -qs tests/unit/test_discovery_retrieval.py
```

| Fixture identity | SHA-256 |
| --- | --- |
| Discovery labels | `f5fe0c40da2888fbb3602492404f54abdba8aa5d9174f546f1ccde04450c9024` |
| Discovery observations | `13ea8e55bb85660ddf2ef15515b29ce7b2df7c2cf695527d7c23451050818e05` |
| Replay manifest | `52b8379a70c451d7af9bd021f02d5cc329c4c353ca0d9456c2f5a4c3496620ea` |
| Replay archive | `d912782748bb9b41745a9332dc245feba76c85f1356f7baeac3267d3ae05c8d3` |
| Replay observations | `87e3c4b168a1a5d3f426ef774ad67e87f11462afc24653871cab2ca327521cf9` |
| Replay extractor | `01ff648320808b4f3069328b2540df2951da31fee35eb43ec733f302a3eb781c` |

## Remaining evidence

- Independently inventoried, permission-reviewed public releases and revisions, including omissions. Synthetic controls cannot establish source coverage, capture latency or real approval precision.
- A frozen prospective cohort with 20 genuine trading sessions, owner usefulness ratings, complete cost records and independent review of missed events and reversals.
- Held-out model evaluations for extraction, theme proposals, Decisions approval and agent replies. No live judge or paid-provider quality was measured here.
- Paired B/C ranking evaluation with sufficient blocks and uncertainty estimates before changing the baseline. Follow with market-outcome comparisons on dated, adjusted prices with leakage controls.
- Production-scale PostgreSQL performance, external MCP interoperability, Telegram delivery and production migration verification remain separate operational checks.

No formula, threshold or model was changed from these small synthetic controls. Use them as regression gates. Tune only against independently labelled development data and confirm on a sealed later holdout.
