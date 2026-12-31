# Headline selection across ten dates

31 December 2026 · [Anonymized scores and labels](https://github.com/whr129/Hello-Stock/blob/ae969aa4698a72746e6797959a77638735875e9a/reports/eval/headline-importance-multiday-20261231.csv) · [Offline replay](../../tests/evaluation/importance_comparison.py) · [Earlier single-day diagnosis](headline-importance-fresh-20261231.md)

**The wider shortlist found more useful stories on all ten dates.** On the three dates held back until the last change, it found 33 additional stories and retained all 25 previously found. The tradeoff was 12 proposed opens without reviewer consensus, up from one. Keep automatic article fetching and delivery off until the additional reading workload is acceptable.

## Decision table

The holdout is the strongest result. Seven other dates informed two rounds of fixes. All figures compare the earlier policy at `ab09aaa` and the final rules with the same live V3 scores at 0.50.

| Measure | Holdout before | Holdout after | All dates before | All dates after |
| --- | ---: | ---: | ---: | ---: |
| Useful stories reaching the shortlist | 25 / 105 | 67 / 105 | 74 / 275 | 184 / 275 |
| Useful stories selected | 25 / 105 | **58 / 105** | 71 / 275 | **158 / 275** |
| Story recall | 23.8% | **55.2%** | 25.8% | **57.5%** |
| Useful headlines / proposed opens | 30 / 31 | 89 / 101 | 98 / 110 | 250 / 285 |
| Precision | 96.8% | 88.1% | 89.1% | 87.7% |
| Headline recall | 15.0% | 44.5% | 16.2% | 41.3% |
| Headline F1 | 26.0% | 59.1% | 27.4% | 56.2% |
| Useful stories found via non-English headlines | 4 / 67 | 27 / 67 | 9 / 172 | 73 / 172 |
| Decisions calls under each policy | 30 | 155 | 79 | 420 |
| Estimated cost for those calls | $0.0010865 | $0.0054737 | $0.0028095 | $0.0148595 |

```text
Useful story coverage            Before                After
Final holdout                    █████       24%       ███████████    55%
All sampled dates                █████       26%       ███████████▌   57%
Non-English reports, all dates   █            5%       ████████▌      42%
```

**What is still missed?** Of 105 useful holdout stories, 38 had no useful headline on the shortlist. Another nine reached it but did not survive selection. Across all dates those counts were 91 and 26. Opening every article would add unmeasured fetch and extraction costs. This experiment ends at reading priority.

## Changes and tradeoffs

| Area | Implemented change | Evidence and limits |
| --- | --- | --- |
| Candidate selection | Keep direct cases narrow. Add a review path for substantial titles led by a company, naming multiple companies or carrying financial figures. Filter tips, promotions, entertainment and stale periods. | More candidates reached the same model. The 420 calls cost 5.3× the previous policy. Weak matches never become automatic B/B2 picks. |
| Multilingual retrieval | Match business actions in the original text, fold accents for matching and recognize unspaced phrases before decomposing Hangul. Support Latin names next to kana and Hangul. | Of 550 non-English headlines, useful picks rose from 9 to 99. The paired archive fixes the original ticker matches. Boundary improvements for newly matched names have regression coverage only. |
| Company involvement | Separate affected companies and counterparties from comparison, broadcast, platform-use and merchandise mentions. Preserve noun uses of “launch” and parent announcements naming a brand. | On 951 agreed issuer links, retained 949 versus 942. Of 162 agreed incidental links, 139 still passed attribution versus 156 before. Four incidental links reached final picks in each policy. Company attribution remains a weak point. |
| Syndication | Check short station and wire credits, including dash separators and exact publisher domains. Preserve the full claim, time, issuer, excerpt and correction checks. | On the holdout, duplicate exclusions rose from 22 to 29. Every excluded copy had a retained representative in its reviewer group. This does not establish that every pair was correctly merged. |
| Outage bursts | One reading slot per issuer and identical service set within six hours. Require at least two registered names. Keep recognized updates, figures, statements and recovery notices separate. Preserve all source records. | On a development incident, repeated useful picks fell from 25 to 7. An earlier rule hid a company statement and was rejected. Geographic differences and unrecognized language variants can still matter. |

### Why these choices

- [Google's retrieval and scoring architecture](https://developers.google.com/machine-learning/recommendation/overview/types) supports combining cheap candidate sources before scoring. The extra path tests whether an English keyword gate was limiting recall.
- [Unicode text segmentation](https://www.unicode.org/reports/tr29/#Word_Boundaries) explains where default boundaries need local tailoring. We kept original titles unchanged for evidence and model review.
- [Escoter et al. on entity salience in business news](https://aclanthology.org/E17-1103/) motivated separate checks for issuer involvement. Their full-text methods do not establish the quality of these headline heuristics.
- [SemEval multilingual news similarity](https://aclanthology.org/2022.semeval-1.155/) and [Miranda et al. on streaming news](https://aclanthology.org/D18-1483/) motivate measuring stories independently of headline volume. Similar wording alone cannot establish an identical claim.

## Daily results

Dates are UTC in December 2026. The final holdout dates were selected last. This was a retrospective test on unseen samples, not a forward trial.

| Date | Sample | Useful stories | Found before → after | Proposed opens | Model calls |
| --- | ---: | ---: | ---: | ---: | ---: |
| 08 · holdout | 153 | 44 | 11 → 26 | 11 → 41 | 14 → 64 |
| 10 · holdout | 148 | 38 | 8 → 20 | 13 → 38 | 9 → 57 |
| 14 | 169 | 41 | 21 → 25 | 38 → 42 | 6 → 40 |
| 15 | 65 | 18 | 5 → 11 | 8 → 15 | 7 → 27 |
| 16 | 76 | 17 | 5 → 10 | 8 → 18 | 7 → 28 |
| 17 | 121 | 26 | 3 → 18 | 7 → 36 | 8 → 48 |
| 18 · holdout | 79 | 23 | 6 → 12 | 7 → 22 | 7 → 34 |
| 21 | 112 | 18 | 4 → 8 | 4 → 18 | 8 → 35 |
| 22 | 107 | 23 | 5 → 13 | 8 → 34 | 8 → 52 |
| 23 | 88 | 27 | 3 → 15 | 6 → 21 | 5 → 35 |

Without the largest outage group, coverage still rose from 70/274 to 157/274. A group counts once per UTC date. Updates can form separate groups, and one event spanning two days may count twice.

## What the experiment cost

**$0.0370097 estimated for 1,042 live calls.** The audit also scored skipped and direct cases, paying once per unique request. Policy costs above are subsets of this spend. Applied to this sample, the wider queue would add $0.01205. It would send 420 of 1,042 unique inputs for scoring. These six snapshots per date cannot establish a monthly production bill.

| Sample | Headlines | Calls | Input tokens | Refusals | USD |
| --- | ---: | ---: | ---: | ---: | ---: |
| First four dates · D | 386 | 353 | 124,398 | 10 | $0.0124398 |
| Next three dates · V | 352 | 325 | 116,865 | 1 | $0.0116865 |
| Final three dates · H | 380 | 364 | 128,834 | 7 | $0.0128834 |
| **Total** | **1,118** | **1,042** | **370,097** | **18** | **$0.0370097** |

All isolated reservations settled. Usage had no cache reads or writes. [GPT-6 Luna Decisions pricing](https://developers.openai.com/api/docs/guides/decisions) was $0.10 per million uncached inputs, before credits. Median request time was 136 ms and p95 was 188 ms. The original policy encountered one [refusal](https://developers.openai.com/api/reference/resources/decisions/methods/create) in its queue, the proposed policy eight. We retained charges and recorded no probability. We never retried or substituted zero.

## Reproducibility and limits

1. Sample one public [GDELT Project](https://www.gdeltproject.org/) [article metadata archive](https://blog.gdeltproject.org/announcing-the-gdelt-article-list-rss-feed/) near 02, 06, 10, 14, 18 and 22 UTC per date under the [GDELT terms](https://gdeltproject.org/about.html). Across 60 windows, 122,570 records yielded 1,305 exact-title matches. Exclude 96 outside the preceding 24 hours or with invalid dates, 90 previous title matches and one unsafe input. Discovery and source dates cannot verify event time.
2. Include every remaining row, even skips and copies. Two blind LLM reviewers agreed on reading value for 1,070/1,118. A positive requires both to mark M and agree on an involved company. A separate blind reviewer grouped same-day stories. These are proxy labels. No article truth, financial impact or market return was tested.
3. Reuse the exact GPT-6 Luna [V3 question](headline-importance-prompts-20261231.md) and ticker hints. The model saw public titles, symbol hints and attribution only. Route `high` directly and require a probability of at least 0.50 for `review` and `extra`. All other routes stay outside the picks. D and V include their initial routes in `first`. The headline and story counts above use the final replay in `after`.
4. Replay the anonymized inputs with `PYTHONPATH=src .venv/bin/python tests/evaluation/importance_comparison.py`. Per-row request IDs share charges. Private headlines, URLs, prompts with user data and provider content are excluded. This does not replay production scheduling, database retrieval limits, embeddings, Telegram or delivery.
