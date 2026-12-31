# Headline review and article extraction

31 December 2026 · Local pre-deployment evaluation · [Headline comparison](headline-importance-all-20261231.md) · [Article results CSV](https://github.com/whr129/Hello-Stock/blob/ae969aa4698a72746e6797959a77638735875e9a/reports/eval/article-events-20261231.csv)

[Follow-up on 368 publisher hosts and 64 releases](publisher-grounding-20261231.md) supersedes the download coverage and cost estimates below.

**Use Decisions for every permitted, deduplicated GDELT lead. Keep automatic article extraction off.** The new policy covered 66 more useful stories in the ten-day replay for an estimated $0.96 more per month. The best article method returned a fully supported result on only four of eight fresh releases.

## 1. Which links are worth opening?

The [collector](../../src/news_agent/v2/headlines.py) cleans, matches companies, holds conflicting revisions and groups copies. The [worker](../../src/news_agent/v2/headline_review.py) sends a title, GDELT attribution and ticker hints. It selects a link at a probability of at least 0.50. A valid zero overrides a strong local cue. Unavailable scores retain the deterministic reading decision. This queue gives no authority to download an article, confirm a company relationship, rank a verified theme or send an alert.

| Ten-day replay | Prior shortlist + Decisions | Local fallback alone | Decisions on all + fallback |
|---|---:|---:|---:|
| Useful stories covered | 158/275 (57.5%) | 184/275 (66.9%) | **224/275 (81.5%)** |
| Useful non-English stories covered | 73/172 | 89/172 | **141/172** |
| Useful headlines / selected | 250/285 | 308/466 | 409/495 |
| Headline precision | **87.7%** | 66.1% | 82.6% |
| Selected without reviewer consensus | 35 | 158 | 86 |
| Unique model requests | 420 | 0 | 974 |
| Replay cost at recorded usage | $0.01486 | $0 | $0.03458 |

Of [1,118 labeled headlines](https://github.com/whr129/Hello-Stock/blob/ae969aa4698a72746e6797959a77638735875e9a/reports/eval/headline-importance-multiday-20261231.csv), attribution and grouping left 975 eligible leads with 974 unique request bodies. The new staging logic selected the same 975 in the archived daily batches. Eighteen calls returned refusals. Local rules selected eight of those, six useful, adding two stories to the 222 covered by valid positive scores. The previous holdout dates improved from 58/105 to 86/105. These dates have already influenced design. This replay reused prior live scores and incurred **$0 in new charges**.

Reading priority is a weak indication of event quality. Selected headlines contained 28 incidental company links, up from four. One [Microsoft story](https://torrentfreak.com/microsoft-envisions-a-blockchain-based-bounty-system-to-catch-pirates-210815/) scored 0.76 on December 15, 2026. Its canonical URL matched archived case D21, but the publisher dated it August 15, 2021. Require an original publisher timestamp before treating a lead as fresh.

## 2. Can we obtain the full article?

**Publisher coverage is the first blocker.** The 495 selected leads spanned 368 hosts. Zero matched the tested GOV.UK source. There were no requests to those 368 hosts in this download test. The [GDELT terms](https://gdeltproject.org/about.html) cover its released datasets. Article processing requires a separate publisher policy.

The [download probe](../../tests/evaluation/article_probe.py) retrieved 24 real Competition and Markets Authority (CMA) releases through the [GOV.UK Content API](https://content-api.publishing.service.gov.uk/reference.html). These are curated English releases from one structured source. This measures retrieval on known pages. It leaves general news sites, paywalls, non-English article bodies and publisher coverage unmeasured.

| Download measure | Observed |
|---|---:|
| Usable bodies, first set / fresh set | 16/16 and 8/8 |
| Correct issuer agency, title, path, dates and active status | 24/24 |
| Median / p95 request time | 460 / 522 ms |
| Cleaned length, mean and range | 719 words, 378–1,129 |
| Decoded API payloads | 443,352 bytes total |
| Publisher or model fee for download | $0 |

Only the fixed HTTPS host and paths were permitted. The probe rejects redirects, oversized responses, bad dates and withdrawn releases. It keeps narrative paragraphs and list items and excludes block quotes and contact lines. The 24/24 result does not establish that every source sentence was preserved.

## 3. What can we extract?

One independent agent labeled action, full company set and acceptable supporting paragraphs before each set of predictions. A result counts only if the action, all companies and one standalone supporting paragraph match. Multiple required passages or an abstention count as a miss. This is a test of regulatory event candidates. Dates came from the publisher. Amounts, financial periods, revenue impact, correction chains and market outcomes were outside the task.

| Method | Correct action | Exact company set | Supported / 24 | Supported on 8 fresh | API cost for 24 |
|---|---:|---:|---:|---:|---:|
| Existing issuer parser | — | — | 0 | 0 | $0 |
| Decisions, full cleaned text | 21 | 20 | 7 | 0 | $0.0044712 |
| Decisions, first five paragraphs | 23 | 20 | 7 | 0 | $0.0025509 |
| Full text + local citation check | 21 | 20 | 18 | 4 | Same full-text calls |
| **Five paragraphs + local citation check** | **23** | **20** | **19** | **4** | **Same five-paragraph calls** |

The [issuer parser](../../src/news_agent/discovery/extraction.py) abstained on all 24. Its commercial actions and fiscal periods do not describe most regulatory releases. Preserve those checks for issuer evidence.

The [experiment](../../tests/evaluation/article_events.py) used GPT-6 Luna Decisions with one action choice, one paragraph choice and per-company predicates. It used body text alone, without the title, reference labels or issuer hints. An absent company was included as a negative control on every call and was never selected. Full and shortened requests had median response times of 241 and 235 ms.

The model often found the right action and returned no paragraph. After the first 16 releases, we added a local check that requires the predicted companies and a matching action phrase in one of the first 12 downloaded paragraphs. It checks the suggested paragraph first, then scans locally. This costs no extra tokens. The five-paragraph version proposed 20 citations, of which 19 matched. The first 16 informed that rule, so the **4/8 fresh result** is the more useful decision metric. Four supported results came from four proposed citations on those eight. The sample is small and has no independent second adjudicator.

| Failure | What to change before automatic use |
|---|---|
| A06 combined a Microsoft inquiry with Microsoft and Amazon cloud changes. The method proposed one incomplete event. | Split actions and counterparties before choosing evidence. Hold a multi-action article when only one claim survives. |
| B04 named Apple and Google but the citation rule missed an investigation expressed in different wording. | Test variants of investigation language with negative controls for historical cases. |
| B05–B07 involved Giphy, Figma, Activision and Ubisoft outside the nine-name test vocabulary. | Retain named counterparties as unverified text even outside the registry. Require evidence for each role. Never infer a ticker or add a company automatically. |
| B05 and B07 required more than one passage to establish all roles and the current decision. | Test linked citations and distinguish the earlier decision from the current one. |

## 4. What would a month cost?

**Headline review alone is about $1.48 per 30 days.** Five complete holiday-period dates yielded 6,938 eligible requests from 9,747 observations, or 41,628 projected requests. The measured headline mean was 355 tokens. The ten-day replay selected 495/975 links. Applying that rate suggests about 21,134 potential opens. This mixes two samples and estimates workload, not publisher access or a guaranteed monthly bill.

| Share of selected links with usable, permitted bodies | Bodies per month | Headlines + first five paragraphs | Headlines + full text |
|---|---:|---:|---:|
| 0% | 0 | $1.48 | $1.48 |
| 10% | 2,113 | $1.70 | $1.87 |
| 25% | 5,284 | $2.04 | $2.46 |
| 50% | 10,567 | $2.60 | $3.45 |
| 100% | 21,134 | **$3.72** | **$5.42** |

These are uncapped demand estimates using [OpenAI Decisions pricing](https://developers.openai.com/api/docs/guides/decisions) at $0.10 per million uncached input tokens. The live extraction run consumed 70,221 input tokens, no cache reads or writes, and **$0.0070221 across 48 settled calls**. Sending five paragraphs saved 43% of extraction tokens. At the maximum scenario, the shorter path leaves about $0.28 before the shared $4 optional-work stop within the $5 monthly budget. Other discovery work consumes that headroom. The actual worker falls back to local priority when spending is blocked.

At the measured response size, 21,134 successful downloads would transfer about 390 MB of decoded JSON a month. Hosting, bandwidth, storage, other models, alerts, regional premiums, taxes and credits are excluded. No production setting, paid launch or notification changed.

## Audit and rollout

The isolated PostgreSQL/pgvector suite passed 1,734 tests with one opt-in external source-pack check skipped. Ruff and Alembic schema checks passed. Scheduler integration used a mocked provider, and the article experiment used the live Decisions endpoint.

- [Development URLs](../../tests/evaluation/benchmarks/articles.csv) and [fresh URLs](../../tests/evaluation/benchmarks/articles.csv) identify the articles. [Paired results](https://github.com/whr129/Hello-Stock/blob/ae969aa4698a72746e6797959a77638735875e9a/reports/eval/article-events-20261231.csv) include request and body hashes, independent labels, selected paragraphs, costs and latency. Each article appears twice and was downloaded once.
- Run `PYTHONPATH=src .venv/bin/pytest -q tests/evaluation/test_article_probe.py` for the offline checks. To repeat public retrieval, run `PYTHONPATH=src .venv/bin/python tests/evaluation/article_probe.py --output data/new-cma` and repeat with `--holdout --output data/new-cma-confirm`. Compare body hashes before reusing paragraph labels. Neither command sends model requests.
- [Launch only the headline queue](../../docs/v2-capture.md#headline-reading-queue) after reviewing the production scope, permission window, rate expiry and shared cap. Keep automatic extraction off until independently reviewed pages from actual publishers demonstrate dated, attributable events. Retain existing Telegram ordering and issuer admission rules.

Source material from the UK Competition and Markets Authority on [GOV.UK](https://www.gov.uk/help/terms-conditions). Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).
