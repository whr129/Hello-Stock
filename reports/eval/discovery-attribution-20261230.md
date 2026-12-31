# Company attribution before discovery ranking

30 December 2026 · Local replay with live GPT-6 Luna selections · No deployment

**Keep B for the daily report.** With the company filter, B returned ten
useful leads in ten daily slots, up from eight. B2 and C each returned nine.
C did best on half-days, which reuse the same news. Test that advantage on
new dates before paying for C in the bot.

## What changed

The collector keeps its original observations. At read time the
[filter](../../src/news_agent/v2/pool.py) checks each company separately.
It removes mentions where a third party uses a platform, sells a product
or describes a supplier. A company with its own action, outage or direct
role can stay. Company queries require the requested ticker to survive.
Old receipts still resolve to the same permitted revision and lose any
unsupported ticker label. No ranking weights, verified records or permissions changed.

In the five daily samples this reduced business candidates from 167 to 152.
It removed the police Facebook group from Meta's leads and the theft of branded
chips from Nvidia's. It also kept genuine recall, launch and outage headlines
that a broader rule could lose.

## Daily results

Each cell shows before → after. Two blind reviewers had to agree that a lead
described a specific company development worth investigating. Empty slots
earn zero. nDCG@2 gives the first slot more weight.

| Method | Useful slots | Useful first picks | nDCG@2 |
| --- | ---: | ---: | ---: |
| B · deterministic | 8 → **10** / 10 | 5 → 5 / 5 | 0.845 → **1.000** |
| B2 · weighted rules | 8 → 9 / 10 | 5 → 5 / 5 | 0.845 → 0.923 |
| C · B2 shortlist with titles | 7 → 9 / 10 | 4 → 5 / 5 | 0.723 → 0.923 |
| Control · C without titles on B2 | 5 → 5 / 10 | 2 → 3 / 5 | 0.477 → 0.523 |
| Control · C with titles on B | 6 → 9 / 10 | 3 → 4 / 5 | 0.600 → 0.877 |

**One of 47 model responses failed selection validation.** On Dec 26 the
host served B2's pair, worth one useful slot. The other four daily C calls
delivered 8/8 useful picks. The C result above includes the fallback and its
cost. Of C's two extra daily hits, one came from replacing the chip-theft
story on Dec 25 and the other from the Dec 26 fallback. On Dec 26, B kept a
reported job cut where B2 favored a conditional revenue forecast.

| Sensitivity check | B | B2 | C with titles | C without titles |
| --- | ---: | ---: | ---: | ---: |
| Ten half-days, 20 slots | 14 → 16 | 15 → 16 | **17 → 18** | 11 → 11 |
| Other stories on the same dates, 10 slots | 8 → 9 | **10 → 10** | 9 → 9 | 9 → 9 |
| Dec 30, midnight–04:00 ET, 2 slots | 2 → 2 | 1 → 2 | 2 → 2 | 2 → 2 |

Six of 21 headline-aware C calls had unchanged B2 candidate lists. Three
returned a different selection or order, with 11 useful slots in both runs.
The model can vary even with identical candidates. The other 15 windows
went from 24 to 27 useful slots. These windows overlap and cannot establish
an independent improvement rate.

## Did the company match improve?

Two separate blind reviewers assessed all 183 distinct headline and ticker
combinations in the combined shortlists. A direct match requires at least
one named company to be involved in the development. The reviewers agreed
on 182. This check measures company involvement separately from usefulness.

| Shortlist classification | Before | After |
| --- | ---: | ---: |
| Both reviewers found direct involvement | 141/173 (81.5%) | 150/168 (89.3%) |
| Both found only incidental mentions | 25/173 (14.5%) | 12/168 (7.1%) |
| Unclear or split | 7/173 | 6/168 |

Of 15 combinations that left the shortlists, 14 were incidental and one
was disputed. Nine of ten replacements were direct. The remaining replacement
concerned fund holdings. All three methods had zero agreed incidental picks
in the five daily top pairs after filtering. Twelve incidental matches remain
deeper in the combined sample. English wording rules can miss indirect
relationships, especially supplier effects. The review cannot measure
recall across all collected news or validate each ticker in a multi-company title.

## Cost and latency

| Metric | Before | After |
| --- | ---: | ---: |
| B or B2 incremental model spend | $0 | $0 |
| C with titles on B2, 21 calls | $0.007205 | $0.006475 |
| C without titles on B2, 21 calls | $0.006761 | $0.006194 |
| C with titles on B, 5 calls | $0.001996 | $0.002026 |
| **All 47 calls, estimated at standard rates** | **$0.015961** | **$0.014695** |
| Conservative evaluation ledger | $0.01596156 | $0.01585102 |
| C with titles on B2, five daily calls only | $0.001823 | $0.001905 |
| Median daily C selection time | 2.95 s | 3.71 s |
| Median local daily Telegram handler, B / B2 | 95 / 130 ms | 103 / 142 ms |

The two experiments together cost an estimated **$0.030656**. The rerun
used 54,223 input tokens, including 36,745 cache writes and 12,848 cache
hits, plus 19,020 output tokens. [OpenAI standard pricing](https://developers.openai.com/api/docs/pricing)
per million was $0.10 for ordinary input, $0.125 for 30-minute writes,
$0.01 for cache hits and $0.50 for output. The ledger charges hits at the
ordinary input rate and rounds each call up. All 47 reservations settled.
Cache reuse explains most of the 7.9% reduction. The five daily calls alone
cost slightly more. At that usage, 30 daily selections would cost about
$0.0114, or $0.0121 without cache discounts. Estimates exclude credits,
taxes, reviewer time, infrastructure and Telegram delivery.

## How to audit the comparison

- [Prior study](discovery-pool-b2-20261230.md) · [Before CSV](https://github.com/whr129/Hello-Stock/blob/ae969aa4698a72746e6797959a77638735875e9a/reports/eval/discovery-pool-b2-20261230.csv) ·
  [After CSV](https://github.com/whr129/Hello-Stock/blob/ae969aa4698a72746e6797959a77638735875e9a/reports/eval/discovery-attribution-20261230.csv) ·
  [Blind company labels](https://github.com/whr129/Hello-Stock/blob/ae969aa4698a72746e6797959a77638735875e9a/reports/eval/discovery-attribution-labels-20261230.csv)
- The same 12,812 observations from [The GDELT Project](https://www.gdeltproject.org/)
  covered 100 tracked symbols. Dec 24 supplied history. Dec 25–29 supplied
  five New York days. Dec 30 supplied four hours. The main sample retained
  4,737 displayable records from hourly positions 1–40. Positions 41–80
  supplied another 2,309 after overlap removal. All 42 original deterministic
  shortlists reproduced before applying the filter. Both runs used the same
  [Article List metadata](https://blog.gdeltproject.org/announcing-the-gdelt-article-list-rss-feed/)
  and [source terms](https://gdeltproject.org/about.html). Only permitted
  title metadata and ranking signals went to the model with storage disabled.
- Join calls by `sample`, `start_utc` and `model_input`. For the primary
  comparison use `daily` and `headlines`. Compare the first two codes in
  `b_order` and `b2_order` with `model_selection`, the delivered C order.
  Count codes in both judge columns. The ideal nDCG order uses useful items
  in the combined shortlist for that window. Reused candidates retained
  their original usefulness votes. New candidates were reviewed blind.
  Company labels use D for direct, I for incidental and U for unclear.
  `discounted_usd` applies observed cache discounts. `estimated_usd` retains
  the conservative calculation before ledger rounding.
- A local PostgreSQL replay reproduced both orders in all 16 main windows.
  The Telegram handler passed 12 daily requests, 12 exact replies and eight
  weekly or company requests with simulated delivery. Three rejected matches
  were also checked under both rankers against the original receipts.

These dates informed the fix. Treat this as regression evidence, with fresh
dates and [owner review](../../docs/discovery-evaluation.md#ranking-b-versus-c)
still needed for promotion. The scores measure leads worth opening. They do
not establish article accuracy, verified issuer coverage or market returns.
