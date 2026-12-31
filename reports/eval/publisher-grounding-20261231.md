# Which news should Hello Stock open?

31 December 2026 · Local evaluation · [Previous benchmark](article-events-20261231.md) · [Downloads](https://github.com/whr129/Hello-Stock/blob/ae969aa4698a72746e6797959a77638735875e9a/reports/eval/publisher-downloads-20261231.csv) · [Headlines](https://github.com/whr129/Hello-Stock/blob/ae969aa4698a72746e6797959a77638735875e9a/reports/eval/headline-attribution-20261231.csv) · [Events](https://github.com/whr129/Hello-Stock/blob/ae969aa4698a72746e6797959a77638735875e9a/reports/eval/event-grounding-20261231.csv)

**Keep the headline attribution fix. Hold automatic article extraction.** Seven unnecessary opens disappeared without losing a labeled useful story. The event check supported just two of ten unseen releases. Even on the full sample, eight of 44 proposed citations failed the strict test.

## Live headline comparison

The same 1,118 labeled GDELT observations across ten dates went through company matching and deduplication. The baseline uses [previous live answers](https://github.com/whr129/Hello-Stock/blob/ae969aa4698a72746e6797959a77638735875e9a/reports/eval/headline-importance-multiday-20261231.csv). The rerun sent each distinct permitted title and symbol packet to Decisions again. The threshold stayed at 0.50 with deterministic fallback only for unavailable scores.

| Metric | Before | After |
|---|---:|---:|
| Eligible leads / unique calls | 975 / 974 | 964 / 963 |
| Useful headlines / selected | 409 / 495 | 409 / 488 |
| Selection precision | 82.6% | 83.8% |
| Useful stories covered | 224 / 275 | 224 / 275 |
| Incidental company links in selections | 28 | 21 |
| Previously held-out dates, useful stories | 86 / 105 | 86 / 105 |
| Model cost at recorded usage | $0.0345755 | $0.0341705 |

The [attribution filter](../../src/news_agent/v2/pool.py) now recognizes more multilingual posting channels, comparisons and seized products. The 963 live requests returned 945 scores and 18 refusals. Fallback selected eight refusals, six useful. All shared scores or refusals matched the prior run. The improvement came from filtering. The earlier holdout has been inspected, so these results establish regression behavior only.

## Publisher access

The prior test reached zero of the actual publisher hosts. This time the [probe](../../tests/evaluation/publisher_probe.py) selected the most recently observed URL per host from the **original 495 links**. The 368 hosts can share ownership or syndicated material. One URL per host gives equal weight to a small site and a high-volume wire.

| Step | Hosts remaining | Share of 368 |
|---|---:|---:|
| Original host list | 368 | 100% |
| Article GET attempted | 337 | 91.6% |
| HTTP 200 | 313 | 85.1% |
| Matching title, substantial text, no detected restriction | 250 | 67.9% |
| Also dated 0–3 calendar days before observation | 216 | 58.7% |

- 13 robots exclusions and 18 inconclusive robots checks stopped article requests. The remaining network failures were 13 HTTP errors, ten redirects and one incomplete response. No redirect following or access-control workarounds.
- Of 313 responses, 26 showed access restrictions, ten had different titles and 27 had too little text. The 250 passing pages had a median 2,537 paragraph characters. Local GET time was 674 ms median and 1,809 ms p95, excluding robots and waiting.
- The date check found 193 same-day pages and 23 from the prior three days. Another 28 had missing or ambiguous dates, five had later dates and one was four to seven days earlier.

The screen requires normalized title similarity ≥0.72, three distinct paragraphs of at least 40 characters and ≥500 characters in total. Page boilerplate and embedded article dates can pass. **216 is a retrieval estimate.** Complete bodies, publication times and event quality on those sites remain unverified. No article text was retained from this probe or sent to a model. The CSV contains host, observation ID, URL hash and measurements. Exact replay needs the local, hash-pinned URL manifest.

[GDELT](https://gdeltproject.org/about.html) supplied the headline metadata. [Robots rules](https://www.rfc-editor.org/rfc/rfc9309) guide crawling. The project checks a publisher's permitted uses separately before storing or sending content.

## Live event comparison

We downloaded 64 distinct public UK Competition and Markets Authority releases. This separate, licensed English sample tests extraction. It cannot establish multilingual news quality. Each model saw either the first five paragraph positions or the full cleaned release. The local validator could search the first 12 paragraphs in either arm. Source-list company hints and reference labels were withheld.

The old method used nine fixed companies plus a negative control. The new [candidate extractor](../../src/news_agent/discovery/article_events.py) derives up to eight names from the text, including lower-case brands, and asks about parties to the primary action. It checks declared abbreviations, excludes some agreement and platform names, rejects unrelated sentences and screens for negation, speculation and history. Limited evidence pairs can support explicit complementary roles. Candidates have no issuer, ranking or notification authority.

| Across 64 releases | Old five | New five | Old full | New full |
|---|---:|---:|---:|---:|
| Correct action | 53 | 55 | 53 | 57 |
| Exact company set | 23 | 42 | 22 | 37 |
| Action + companies + one reference paragraph | 21 | 34 | 19 | 27 |
| Also accepting pre-labeled evidence pairs | 21 | **36** | 19 | 30 |
| Supported / citations proposed | 21 / 23 | 36 / 44 | 19 / 24 | 30 / 38 |
| Strict citation precision | 91.3% | **81.8%** | 79.2% | 78.9% |
| Cost per 1,000 releases | $0.096 | $0.135 | $0.161 | $0.257 |

Each result must match the action, every party and an accepted citation. Missing or extra companies fail. Abstentions count against coverage. Two additional five-paragraph successes came from linked evidence on B05 and B07. Accepting editorial aliases as a separate diagnostic gives 39/64 for new five. No aliases from the labels went into the extractor. The absent-company control received no positive answers.

| Five-paragraph cohorts | Before | First revised result | Final local checks |
|---|---:|---:|---:|
| [Original A](../../tests/evaluation/benchmarks/articles.csv) + [B](../../tests/evaluation/benchmarks/articles.csv) | 19/24 | 22/24 | 23/24 |
| [C, companies outside the initial list](../../tests/evaluation/benchmarks/articles.csv) | 0/10 | 2/10 | 4/10 |
| [D, new transactions](../../tests/evaluation/benchmarks/articles.csv) | 0/10 | 1/10 | 3/10 |
| [E, name and role ambiguity](../../tests/evaluation/benchmarks/articles.csv) | 2/10 | 1/10 | 4/10 |
| [F, final untouched test](../../tests/evaluation/benchmarks/articles.csv) | 0/10 | 2/10 | **2/10** |

A–E informed revisions. The first revised numbers for A–C used an intermediate prompt. For D and E the final columns replay the same provider answers with stricter local checks. D revealed missed clearance verbs and conditional commitments. E exposed product names and duplicate abbreviations. The last ten releases stayed hidden until the code and labels were frozen. Labels came from independent agent review without human adjudication. Some related transactions recur across releases.

On **F**, five-paragraph action accuracy fell from 8/10 to 6/10 even as exact party sets rose from 0/10 to 5/10. Both proposed citations passed. The other eight produced no supported event. Full text recovered two actions but no additional supported events. Main failures included duplicate legal and trading names, an omitted party, and confusing a blocked transaction with a proposal. The next step is to test explicit legal-name and trading-name mappings and distinguish a final ruling from its historical background on new, permitted publisher articles before enabling automation.

## What the test cost

| New live Decisions use | Calls | Input tokens | USD |
|---|---:|---:|---:|
| GDELT titles | 963 | 341,705 | $0.0341705 |
| CMA comparisons and revisions | 274 | 472,934 | $0.0472934 |
| **Settled in isolated evaluation ledger** | **1,237** | **814,639** | **$0.0814639** |

The [Decisions price](https://developers.openai.com/api/docs/guides/decisions) used here is $0.10 per million uncached input tokens for gpt-6-luna. These are usage-based estimates before credits and taxes. The event CSV includes 48 prior receipts and two short/full rows sharing identical requests. Sum only rows marked `live` for new charges. Headline charges appear once per request. Public HTTP checks incurred no model charges.

### Monthly demand before spending limits

Reapplying the new rules to 9,747 observations on December 25–29 left 6,904 eligible daily requests. Multiplying by six gives 41,424 requests and **$1.47/month** for headlines, previously $1.48. The labeled selection rate of 488/964 implies about 20,970 potential opens. This holiday period and the equally weighted host sample can differ from normal traffic.

| Share of opens with permitted, usable bodies | Monthly bodies | Headlines + five paragraphs | Headlines + full text |
|---|---:|---:|---:|
| 0%, current automatic body workflow | 0 | $1.47 | $1.47 |
| 10% | 2,097 | $1.75 | $2.01 |
| 25% | 5,242 | $2.18 | $2.82 |
| 58.7%, hypothetical date-screen rate | 12,308 | $3.13 | $4.64 |
| 100% | 20,970 | $4.30 | $6.86 |

Five paragraphs saved 47.5% of extraction tokens versus full text. The $4 optional-work stop inside the shared $5 ceiling would allow at most about 18,727 short extractions after headlines at this mean rate, before other discovery spend or reservation headroom. No continuous spend was activated. Hosting, bandwidth, storage and unrelated services are excluded.

### Reproducibility

The isolated PostgreSQL/pgvector suite passed 1,766 tests. The unrelated opt-in external source-pack test was skipped. Ruff and Alembic schema checks passed. All evaluation reservations settled. No deployment, notification or production setting changed.

Run `PYTHONPATH=src .venv/bin/pytest -q tests/evaluation/test_article_grounding.py tests/evaluation/test_article_probe.py tests/unit/test_discovery_pool.py` offline. The [CMA downloader](../../tests/evaluation/article_probe.py) accepts one of `--holdout`, `--fresh`, `--validation`, `--blind` or `--lockbox` plus a new `--output` directory. Omit the cohort flag for A. Verify body hashes before reusing reference positions. The [model packet builders](../../tests/evaluation/article_events.py) have no transport. Redact contact and personal attribution lines while preserving paragraph offsets for live comparisons. F01 had identical short and full input. No production data, credentials or article bodies are in these tables.

Contains public sector information from the UK Competition and Markets Authority on [GOV.UK](https://www.gov.uk/help/terms-conditions) licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).
