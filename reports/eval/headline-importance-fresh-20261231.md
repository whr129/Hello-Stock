# Fresh headline validation

31 December 2026 · [Anonymous scores and labels](https://github.com/whr129/Hello-Stock/blob/ae969aa4698a72746e6797959a77638735875e9a/reports/eval/headline-importance-fresh-20261231.csv) · [Frozen prompts and earlier experiment](headline-importance-prompts-20261231.md) · [Replay checks](../../tests/evaluation/test_importance_decisions.py)

**Hold deployment.** The revised question found seven more useful headlines but covered one fewer estimated story. The gain came from repeated reporting of one incident. Fix the shortlist and duplicate handling before spending more on prompt changes.

## The same 280 recent headlines

Both questions used live GPT-6 Luna and the same 0.50 threshold. The proposed policy would send 120 ambiguous items to Decisions, select 19 directly and skip 141. We scored all 280 for the audit. Only the 120 routed scores affect the policy comparison. The new direct financial-results rule matched zero cases, so this test cannot validate it.

| Measure | V1 original | V3 proposed |
| --- | ---: | ---: |
| Useful / proposed opens | 84 / 105 | 91 / 113 |
| Precision | 80.0% | 80.5% |
| Recall in the sample | 54.5% | 59.1% |
| F1 | 64.9% | 68.2% |
| Estimated useful stories covered | 35 / 67 | 34 / 67 |
| Useful picks excluding the largest group | 48 / 69 opens | 47 / 69 opens |
| Refusals in the review queue | 0 / 120 | 1 / 120 |
| Cost of the 120 routed calls | $0.0038427 | $0.0042686 |

V3 gained 13 useful picks and lost six. In group 71 alone, repeated coverage of a reported Google AI security incident rose from 36 picks to 44 of 51. Outside this group V3 lost one useful pick. The story comparison counts a group once if any selected headline in it received two positive votes. V3 added two groups and lost three. Grouping used headline text alone, so some rewrites may still count separately.

## Where useful headlines were lost

| V3 outcome among 154 useful headlines | Count |
| --- | ---: |
| Selected directly | 8 |
| Selected by Decisions | 83 |
| Skipped before Decisions | 52 |
| Routed and below 0.50 | 10 |
| Routed and refused | 1 |

**Start upstream.** The 52 skipped positives included 27 story groups with no useful representative on the shortlist. Scoring the 141 sampled skips offline with their live audit scores would add 38 useful picks and 14 without consensus. That would raise coverage to 52/67 groups with 129 useful picks in 165 opens. This measures potential. The skips were sampled, so it cannot forecast the full feed's cost or recall.

1. Compare a wider multilingual shortlist against the frozen one. Keep an independent sample of skips in every run.
2. Group rewrites before paid review and count distinct useful stories. Preserve link provenance, updates and contradictory claims. Check the subject before direct selection. Ten of the 11 direct picks without consensus concerned another company's security incident and mentioned Google as context.
3. Retest on multiple days, including reported financial results. Require broader story coverage at comparable precision before promotion. Validate article evidence separately.

## Why the five earlier scores were missing

Each original V3 request body matched its earlier digest. All five one-time replays returned HTTP 200 with the expected model, the right question name, **`type=refusal`** and no probability. Each billed exactly the original input count. The [Decisions answer contract](https://developers.openai.com/api/reference/resources/decisions/methods/create) provides no reason for a refusal. The earlier logs lost the answer type, so this strongly supports the explanation without proving the original responses or the provider's internal trigger.

| Earlier case | Subject | Input tokens each time | Both reviewers wanted it |
| --- | --- | ---: | --- |
| 210 | Rocket launch | 55 | No |
| 397 | Chip production capacity | 64 | No |
| 411 | Satellite launch | 58 | No |
| 420 | Outsourcing and outages | 49 | Yes |
| 426 | Annual outage recap | 65 | No |

V1, V2 and V4 previously returned valid probabilities for all five identical headline and ticker pairs. The pattern appears specific to those inputs paired with the V3 question. It does not identify a trigger word. Successful predicates and refusals both omitted the top-level status. A missing status cannot diagnose failure.

The fresh audit also found five V3 refusals. IDs 88, 119 and 134 were sampled skips, 301 was a direct pick and 203 alone needed a score. Another useful headline covered its group. V1 scored all 311. The [evaluation parser](../../src/news_agent/v2/importance.py) now distinguishes refusal, malformed answers and invalid probabilities. Leave refused items searchable, count usage and abstentions, and never substitute zero or automatically retry.

## Cost and audit

| Live requests | Calls | Uncached input tokens | Estimated USD |
| --- | ---: | ---: | ---: |
| V1 full sample | 311 | 99,952 | $0.0099952 |
| V3 full sample | 311 | 110,265 | $0.0110265 |
| Earlier V3 diagnostics | 5 | 291 | $0.0000291 |
| **Total** | **627** | **210,508** | **$0.0210508** |

All 627 reservations settled and matched the usage records. [OpenAI pricing](https://developers.openai.com/api/docs/guides/decisions) was $0.10 per million uncached inputs. No cache reads, writes or output tokens were reported. The routed estimates above are subsets of this spend. These estimates precede credits and exclude reviewer time. Median / p95 request times were 135 / 186 ms for V1 and 138 / 185 ms for V3.

## Sampling limits

- We used [The GDELT Project](https://www.gdeltproject.org/) public [article metadata](https://blog.gdeltproject.org/announcing-the-gdelt-article-list-rss-feed/) under its [data terms](https://gdeltproject.org/about.html). One minute archive per quarter hour from 30 December 10:00 to 31 December 10:00 UTC yielded 96 snapshots and 253,093 records. The development-overlap check removed 233 matching title keys from 1,713 deduplicated leads. Underlying events could recur.
- From 1,480 unseen leads we included all 151 shortlisted items and 160 of 1,329 skips by deterministic hash sampling. The 311 inputs covered 24 ticker hints. Only the public title, hints and source attribution went to the model. No article bodies, private votes, production exports or Telegram data were used in the requests.
- We rechecked the archive hashes and matched each title and URL key to its source date. The main table uses the 280 dated inside the window. Thirty predated it and one was timestamped just after cutoff. A metadata date cannot establish that a development is new. On **all 311** V1 selected 94 useful items in 116 opens and covered 37/73 groups. V3 selected 101 in 124 and covered 36/73.
- Two blind LLM reviewers labeled before scoring. Both had to choose M (worth opening). I indicates incidental, C commentary, N routine and U unclear. The reviewers agreed on the binary decision in 254/280 cases. This measures reading priority against a proxy, with no verification of the underlying claims. Partial feed sampling and a concentrated news cycle limit generalization.
- In the CSV, `high` bypasses the model, `review` and `extra` require a score, and `keep` stays searchable. Blank scores are refusals. Run `PYTHONPATH=src .venv/bin/pytest -q tests/evaluation/test_importance_decisions.py` to verify the frozen comparison without paid requests.
