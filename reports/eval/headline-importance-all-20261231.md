# Should Decisions score every deduplicated headline?

31 December 2026 · [Ten-day experiment](headline-importance-multiday-20261231.md) · [Frozen live scores](https://github.com/whr129/Hello-Stock/blob/ae969aa4698a72746e6797959a77638735875e9a/reports/eval/headline-importance-multiday-20261231.csv)

**Decision.** Score every permitted, company-attributed lead after deduplication, including direct picks. This simplifies the policy for about $0.02 more per month. The [implementation and article benchmark](article-events-20261231.md) adds deterministic fallback for unavailable answers. The original comparison below counts refusals as abstentions.

## Same ten days, same live scores

| Policy | Current shortlist | Score all | Keep direct picks, score the rest |
| --- | ---: | ---: | ---: |
| Useful stories covered | 158 / 275 | 222 / 275 | 228 / 275 |
| Story recall | 57.5% | 80.7% | 82.9% |
| Non-English stories covered | 73 / 172 | 140 / 172 | 141 / 172 |
| Useful headlines / proposed opens | 250 / 285 | 403 / 487 | 414 / 500 |
| Headline precision | 87.7% | 82.8% | 82.8% |
| Headline recall | 41.3% | 66.6% | 68.4% |
| Proposed opens without reviewer consensus | 35 | 84 | 86 |
| Unique requests / refusals | 420 / 8 | 974 / 18 | 928 / 18 |
| Input tokens | 148,595 | 345,755 | 329,333 |
| Replayed cost for these dates | $0.01486 | $0.03458 | $0.03293 |

Scoring all found 70 stories the shortlist missed and lost six. Keeping direct picks retained those six. All six came from one day. On the **three original holdout dates**, both wider policies covered 85/105 stories at 83.1% headline precision, versus 58/105 at 88.1% for the shortlist. These dates have already been inspected, so this comparison is exploratory.

Opening every positive would increase the reading workload. With all headlines scored, a 0.80 cutoff selected 316 headlines at 88.6% precision and covered 170/275 stories. Raising the cutoff saves downstream work but leaves the API bill unchanged. Measure useful evidence per permitted fetch before turning on automatic downloads.

## Monthly cost for the 100-company pool

The [archived collection](headline-importance-20261231.md#reproduce-and-audit) covers five complete Eastern dates. Reapplying the current rules to 9,747 observations left 6,959 deduplicated leads. Another 21 failed the evaluation input checks. We counted eligible title and ticker pairs once per day. These are scenarios using public metadata, subject to source permission at runtime.

| December 2026 | Shortlist requests | Score all | Keep direct picks |
| --- | ---: | ---: | ---: |
| 25 | 469 | 1,372 | 1,356 |
| 26 | 366 | 1,075 | 1,062 |
| 27 | 346 | 1,042 | 1,031 |
| 28 | 510 | 1,697 | 1,674 |
| 29 | 781 | 1,752 | 1,722 |
| **30-day projection** | **14,832** | **41,628** | **41,070** |
| **Estimated monthly API cost** | **$0.52** | **$1.48** | **$1.46** |

Monthly cost = five-day request count × 6 × observed mean input tokens per call × [$0.10 per million uncached GPT-6 Luna Decisions tokens](https://developers.openai.com/api/docs/guides/decisions). The all-headlines mean was 355 tokens. The holiday sample may understate busy periods. At 3,000 daily requests, the same policy costs about $3.19 per 30 days. With no other usage, roughly 3,756 daily requests would reach the [shared $4 optional-work stop](../../docs/discovery-data-design.md) within the $5 monthly ceiling. Other model work reduces that headroom. These costs exclude article retrieval, extraction, ranking, alerts and credits.

## Replay boundary

No new API charges. The [GDELT Project](https://www.gdeltproject.org/) sample had 1,118 rows. Removing 25 unrelated items, 97 copies and 21 additional repeated notices left 975 leads with 974 unique request bodies. Each policy reused the original V3 score and a 0.50 cutoff. A refusal left the item unscored. Each useful story counts once per date when a selected headline had both reviewers' support and a common company. Labels measure reading value, without verifying article content or market impact.

For offline reproduction, use the CSV's `after` column. The current policy accepts `high` directly and scores `review` and `extra`. For the wider policies include `keep` too, excluding the following repeated notices identified by the batch deduplication pass. Count tokens once per `request`.

```text
V25 V26 V27 V30 V32 V46 V51 V53 V67 V72 V73 V83 V106 V107 V120 V128 V129 V134 V137 V142 V143
```
