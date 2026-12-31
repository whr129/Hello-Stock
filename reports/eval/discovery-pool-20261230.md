# Discovery pool · Should the agent reorder the leads?

30 December 2026 · Pre-deployment evaluation · [Anonymized paired results](https://github.com/whr129/Hello-Stock/blob/ae969aa4698a72746e6797959a77638735875e9a/reports/eval/discovery-pool-20261230.csv)

**Keep B for on-demand leads.** On the first five dates, B put six useful
leads in ten slots and C put five. After tightening the headline filter, B
put eight in ten slots and C put six. The extra model step was inexpensive
but added a median 3.28 seconds and showed no daily improvement.

The question here is which links are worth opening. The production roster
had zero verified issuers. This run cannot establish company or theme ranking
quality, market outcomes or whether the underlying claims are true.

## Results

| Sample | Windows | Useful slots B | Useful slots C | B nDCG@2 | C nDCG@2 | C minus B |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First daily comparison, Dec 25–29 | 5 | 6/10 | 5/10 | 0.645 | 0.477 | −0.168 |
| Half-day sensitivity, same dates | 10 | 11/20 | 11/20 | 0.561 | 0.561 | 0.000 |
| Revised filter, same five dates | 5 | 8/10 | 6/10 | 0.845 | 0.600 | −0.245 |
| Fresh Dec 30, midnight to 04:00 ET | 1 | 2/2 | 1/2 | 1.000 | 0.613 | −0.387 |

The half-days and revised dates reuse observations. Do not add the rows
together as independent days. The revised result measures the fix on known
data. The last row is the only new window after that fix.

| Local date | Observations | Symbols mentioned | Screened | First B / C hits | Revised B / C hits |
| --- | ---: | ---: | ---: | ---: | ---: |
| Dec 25 | 1,738 | 37 | 957 | 1 / 1 | 1 / 1 |
| Dec 26 | 1,457 | 37 | 938 | 1 / 0 | 2 / 0 |
| Dec 27 | 1,231 | 37 | 942 | 2 / 2 | 2 / 2 |
| Dec 28 | 3,127 | 51 | 958 | 1 / 1 | 1 / 1 |
| Dec 29 | 2,194 | 48 | 942 | 1 / 1 | 2 / 2 |
| Dec 30, first four hours | 541 | 23 | 160 | — | 2 / 1 |

On the first five daily pairs, C changed the order or contents every day.
It tied B twice and lost three times on discounted gain. Both reviewers'
individual ratings also favored B on discounted gain. With either reviewer's
approval sufficient, daily useful slots were 7/10 for B and 6/10 for C.

## What changed

- A subscription cancellation and a television show cancellation both appeared
  as urgent company corrections. The revised rules look for commercial context.
  They also screen out stock-move commentary, ambiguous uses of “recalls” and
  truncated titles that might hide the company match.
- Dated press keeps priority. The bot removes repeated links and normalized
  titles from the ten leads before filling the remaining discovery slots. A
  quoted reply rechecks the original observation, source and scope.
- Weak context still matters. A ticker can refer to a competitor, a percentage
  can describe a stock move, and an English keyword can have another meaning
  in a foreign-language title. C received only derived hints and could not
  inspect those distinctions. There is no evidence here that C would perform
  the same on fully attributed, dated issuer disclosures.

## Cost and latency

| Run | GPT-6 Luna calls | Input tokens | Output tokens | Estimated USD |
| --- | ---: | ---: | ---: | ---: |
| First daily comparison | 5 | 5,153 | 2,025 | 0.00165625 |
| Half-days | 10 | 10,297 | 4,099 | 0.00328478 |
| Revised daily comparison | 5 | 5,147 | 1,529 | 0.00138200 |
| Fresh window | 1 | 846 | 402 | 0.00028560 |
| **Total** | **21** | **21,443** | **8,055** | **0.00660863** |

All 21 model responses passed validation. The isolated ledger recorded
21 settlements, zero fallbacks and zero outstanding reservations. Its
per-call rounding gives $0.00660866. The evaluation ceiling for this run
was $0.10 inside the existing $10 allowance. No production spend was enabled.

[Standard GPT-6 Luna rates](https://developers.openai.com/api/docs/pricing)
per million tokens were $0.10 input, $0.125 for 30-minute cache writes and
$0.50 output. Of the input tokens, 17,473 were cache writes and zero were
cache hits. The estimate uses provider-reported usage, before account credits
or taxes. B adds no API cost. At the observed average, one C selection per
day for 30 days would cost about $0.0094. This excludes collection, model
approvals, embeddings, alerts, ordinary chat and Codex review time.

The model step took 2.02–6.17 seconds including ledger work. In a disposable
PostgreSQL replay with B, the five full-day Telegram handler requests took
85–109 ms locally, median 87 ms. Network delivery and the remote MCP transport
were excluded. These timings are diagnostic, not a VPS service guarantee.

## How the comparison was run

1. Freeze a read-only extract of public [GDELT](https://blog.gdeltproject.org/announcing-the-gdelt-article-list-rss-feed/)
   metadata. Hash URL paths on the VPS. Keep title, host, observation time,
   revision and possible symbols locally. No private messages or article bodies
   enter the test. Use 2,524 Dec 24 observations for development only.
2. Split by New York calendar day. The five main dates cover 120 observed
   hours, 9,747 observations, 9,618 distinct canonical links, 8,064 titles and
   66 of the 100 configured symbols. The newest 40 matches per UTC hour,
   revision checks and display guards left 4,737 rows for local screening.
   Observation time cannot establish publication time or full source coverage.
3. **B** uses the [local cue filter](../../src/news_agent/v2/pool.py), the
   existing event comparator and ticker diversity. It takes the first two.
   **C** uses the [daily selection contract](../../src/news_agent/discovery/selection.py)
   on the same ordered shortlist of ten, or six in the fresh window.
   Only ticker hints, controlled business categories, conditional and figure
   flags, and age leave the host. No titles, URLs or excerpts go to the API.
   The host binds returned positions to the frozen candidates and rejects
   invalid selections. This is a lead-specific use of B and C.
4. Two independent blind Codex reviewers scored shuffled titles, ticker hints
   and observation dates without arm labels or outputs. Count a hit only if
   both identified a specific company development worth checking. Reject
   commentary, mismatches, vague speculation, promotions and old recaps.
   Agreement was 89/100 initially and 8/8 on additional candidates.
   A useful lead can still be inaccurate or repeated across days.
5. [Score](../../src/news_agent/evaluation/discovery/ranking.py) the first
   two slots. nDCG@2 gives full credit to a useful first item and 0.631 to a
   useful second item, normalized to the best possible order within the
   shortlist. The CSV has one row per call. Reviewer flags align with
   anonymized shortlist IDs in order. No complete event census was labeled,
   so retrieval recall and missed-event rates are unknown.

## Release boundary

The local replay loaded 12,812 observations into disposable PostgreSQL with
hashed link substitutes. All six daily shortlists matched the frozen results.
All six quoted `evidence 2` replies reopened precisely the second item.
`/weekly`, `/leads`, `/leads NVDA` and `NVDA` returned 5, 10, 10 and 2
links. No live Telegram delivery, publisher-page fetch or production change
was part of this test.

The next useful comparison needs consecutive ordinary trading days, including
quiet days, plus owner judgments on missed and repeated events. Keep the
[verified ranking gate](../../docs/discovery-evaluation.md#ranking-b-versus-c)
separate. It requires at least 20 informative daily pairs and ten independent
blocks, an improvement of at least 0.05 with the 95% interval above zero,
and preserved grounding, correction handling and latency. This sample
cannot pass that gate.
