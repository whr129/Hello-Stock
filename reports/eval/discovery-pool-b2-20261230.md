# Which discovery leads are worth opening?

30 December 2026 · Local evaluation · [Anonymized results for all 47 calls](https://github.com/whr129/Hello-Stock/blob/ae969aa4698a72746e6797959a77638735875e9a/reports/eval/discovery-pool-b2-20261230.csv)

**Keep B as the default for now.** B2 tied B on the five daily reports and
did better on a separate set of stories from those dates. C benefited from
seeing headlines, especially in shorter windows. It still returned fewer
useful daily picks and added about three seconds. There is too little
independent history to promote a new default.

## Results

Both reviewers had to agree that the headline described a specific business
development attributable to a matched company and worth investigating.
The denominator is two slots per window. An unused slot earns zero.

| Test | Windows | B | B2 | C with titles | C without titles |
| --- | ---: | ---: | ---: | ---: | ---: |
| Daily, Dec 25–29 | 5 | **8/10** | **8/10** | 7/10 | 5/10 |
| Twelve-hour windows on those dates | 10 | 14/20 | 15/20 | **17/20** | 11/20 |
| Other stories from those dates | 5 | 8/10 | **10/10** | 9/10 | 9/10 |
| Dec 30, midnight–04:00 ET | 1 | **2/2** | 1/2 | **2/2** | **2/2** |

The daily test is primary. The other rows probe sensitivity. The half-days
reuse the full days. The other stories were outside the hourly sample and
excluded duplicate displayed titles and canonical links from the original
sample. They can still cover the same events. Dec 30 was also used in the
[earlier experiment](discovery-pool-20261230.md). Do not pool these rows as
independent dates.

### Did actual headlines help?

| Daily method | Useful / shown | Useful first pick | nDCG@2 |
| --- | ---: | ---: | ---: |
| B, current rules | 8/10 | 5/5 | 0.845 |
| B2, new rules | 8/10 | 5/5 | 0.845 |
| C, B2 shortlist with headlines | 7/9 | 4/5 | 0.723 |
| C, identical B2 shortlist without headlines | 5/10 | 2/5 | 0.477 |
| C, original B shortlist with headlines | 6/9 | 3/5 | 0.600 |

With the shortlist fixed, supplying titles improved daily nDCG@2 by 0.245
and added two useful picks. On Dec 26, C returned only one item. The two
reviewers disagreed about whether the reported exposure to proposed export
restrictions was a concrete new development. Accepting either reviewer's
vote would bring C to 8/10, tied with both deterministic methods.

The [scorer](../../src/news_agent/v2/ranking.py) weights the first position
1 and the second 0.631. The ideal order uses the useful items in the union
of B and B2's shortlists. The full universe of possible events was never
labeled, so the experiment cannot measure retrieval recall.

### Why the methods disagreed

| Date | What the reviewers found |
| --- | --- |
| Dec 25 | B and C picked a theft involving branded chips. The title did not establish a business change at the chipmaker. B2 avoided that miss. |
| Dec 26 | B kept a reported job cut. B2 favored a conditional revenue warning mixed with an outside forecast. |
| Dec 28 | B and B2 treated a police department using Facebook as a Meta development. C chose a named AI factory project instead. |
| Dec 30 | B2 rewarded a third party launching a product that mentioned Google. C picked a regulatory probe and a company-reported data breach. |

**The next improvement should be attribution.** Identify who performed the
action and who was merely mentioned. Check this on new dates before tuning
more weights. The judges evaluated leads, not the truth of the articles,
company performance, or an independently verified issuer ranking.

## What B2 computes

B and B2 share the business screen, exact URL and normalized-title suppression,
ticker diversity and ten-item limit. B2 uses the following
[additive rules](../../src/news_agent/v2/pool.py) before diversification.
Weights were chosen before scoring this comparison and are provisional.

| Signal | Priority points |
| --- | ---: |
| Action word, such as signing, cutting or expanding | +3 |
| Money, percentage or scale figure | +1 |
| Billion or trillion cue | +1 |
| Correction or recall cue | +1 |
| Matched issuer feed host or US government domain | +2 |
| Reuters, AP, Bloomberg, WSJ or FT host | +1 instead of +2 |
| Distinct recognized origins sharing ticker, topic, action and amount | +1 maximum |
| Freshness by time observed | 2 × 2^(−hours / 24) |
| Tentative wording | −2 |
| Commentary or investing-language cue | −2 |
| Same normalized title seen in the sampled 24 hours before the window | −3 |

Time observed breaks ties, followed by a stable ID. The scale cue cannot
measure impact relative to issuer size. Domain recognition estimates
provenance. Cross-reporting never supplies an independent issuer vote.
Of 167 business candidates in the five daily samples, 64 had an action cue,
22 had a figure and eight had a large-scale cue. **No source bonus, cross-report
bonus or prior-title penalty fired.** Their live benefit remains unmeasured.

## Cost and latency

| GPT-6 Luna run | Calls | Title slots | Input tokens | Output tokens | Estimated USD |
| --- | ---: | ---: | ---: | ---: | ---: |
| C with B2 and exact titles | 21 | 201 | 26,430 | 7,902 | 0.00720505 |
| C with B2 and signals only | 21 | 0 | 21,542 | 8,223 | 0.00676068 |
| C with B and exact titles | 5 | 50 | 6,497 | 2,368 | 0.00199575 |
| **Total** | **47** | **251** | **54,469** | **18,493** | **0.01596148** |

All 47 calls settled without fallback or invalid selections. The isolated
ledger rounded each call up and recorded $0.01596156. The estimate is based
on provider usage before credits and taxes. [Standard OpenAI pricing](https://developers.openai.com/api/docs/pricing)
per million tokens was $0.10 input, $0.125 for 30-minute cache writes and
$0.50 output. There were 50,723 cache writes in tokens and zero cache hits.
The run stayed under its $0.10 ceiling within the existing $10 allowance.

For the five primary C reports with headlines, the model step took a median
2.95 seconds and cost $0.001823 in total. At that usage, 30 daily selections
would cost about **$0.011 per month**. B and B2 have zero marginal model cost.
The local Telegram handler took a median 95 ms with B and 130 ms with B2
over those five days. These times exclude network delivery. Costs exclude
other bot functions, infrastructure and Codex review time.

## Evidence and reproducibility

- The [GDELT Project](https://www.gdeltproject.org/) supplied the
  [Article List metadata](https://blog.gdeltproject.org/announcing-the-gdelt-article-list-rss-feed/).
  The frozen extract held 12,812 public observations. Of these, 2,524 on
  Dec 24 provided initial history, 9,747 fell on Dec 25–29 and 541 fell in the
  Dec 30 partial window. The five main dates mentioned 66 of 100 symbols.
- The main sample used the newest 40 records per UTC hour after revision
  checks, with 4,737 passing display guards on Dec 25–29. The additional
  sample used positions 41–80, excluding overlaps, leaving 2,309 observations.
  It was added after seeing the primary results. The ranking rules were frozen.
- The [GDELT dataset terms](https://gdeltproject.org/about.html) and
  [GDELT's model-based news example](https://blog.gdeltproject.org/using-gemini-2-5-as-a-persona-based-news-recommender-service-summarizing-trends-from-a-day-of-global-tariff-trade-war-news/)
  informed a narrow permission decision for GAL title metadata only.
  The [request builder](../../src/news_agent/evaluation/discovery/pool.py)
  checked the feed, current policy, observation ID, scope, title digest and
  display safety. The requests used `store=false`. Publisher links, bodies,
  chat history, private records and judgment labels stayed out of the requests.
- Two blind Codex reviewers agreed on 166 of 173 distinct candidate IDs.
  Reused IDs retained their earlier labels. All new titles were shuffled for
  review. This is a screening proxy. The same owner and time-block requirements
  in the [promotion policy](../../docs/discovery-evaluation.md#ranking-b-versus-c)
  still apply.
- Each CSV row is one model call. To compare the three main methods, keep
  `model_input=headlines`. Take the first two IDs of `b_order` and `b2_order`,
  then compare with `model_selection`. A hit is any ID in both `judge_a` and
  `judge_b`. The controls use `signals` for B2 without titles and `oldrank`
  for B with titles. All CSV identifiers are local study codes.
- Local PostgreSQL replay reproduced both orders for all 16 main windows.
  Twelve daily handler requests and twelve quoted `evidence 2` replies
  selected the expected hashed links. Weekly and ticker requests were also
  checked. No live Telegram messages, VPS changes, issuer enrollment or model
  activation occurred. The default remains `DISCOVERY_POOL_RANKING=B`.
