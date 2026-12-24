# Hello Stock · V2 evaluation

24 December 2026 · [Migration and user guide](../../docs/v2-migration-report.md) · [Reproduce the benchmark](../../docs/v2-benchmark.md) · [Tradeoffs and trials](v2-tradeoffs-20261224.md)

**Keep the six-company pilot running and daily reports paused.** Five commands were misrouted and some issuer pages lost the actual results. Both defects are fixed. The score helps separate larger from smaller one-day moves across this sample. A simple earnings flag accounts for much of that separation. Keep the current ranking formula while collecting prospective evidence.

## What works

| Surface | Evidence from this run | Limit |
| --- | --- | --- |
| Commands | 12/12 functionally correct after the fix, up from 7/12. Live judge accepted 12/12 | Real supervisor and isolated PostgreSQL. No production conversations |
| Stored research | 13/13 handler cases passed the final live judge and programmatic checks | Real in-process MCP handlers with synthetic reads and a fake Telegram client |
| Alert classification | 80/84 correct routes. All 28 urgent cases detected, zero false urgency at 0.70 | Balanced cases. No estimate of real-world false alerts per day |
| Delivery and recovery | Seven simulated cycles suppressed seven duplicates. Eight pinned replies resolved. Seven cross-chat attempts were denied. Ambiguous sends stopped retries | Rehearsal only. No test messages sent |
| Database and package | 435 unit, 220 regression and one dataset check passed, including the PostgreSQL migration round trip. Ruff and Python compilation passed | 656 passed. One opt-in external test run separately. No dedicated type checker |
| Free RSS sources | 36/36 from the VPS on the comparative check. 31/36 on the Mac | Five Nasdaq feeds returned HTTP 403 on the Mac. The opt-in Mac test failed. Three keyed providers were excluded |
| General chat, web search and memory writes | Existing regression coverage ran | No new live web-answer quality benchmark, destructive memory test on user data or remote Codex session |

### What the judge missed

The initial judge accepted 11/12 command answers even though five handlers returned the wrong response. The adapter had dropped routing state. The repair restores the selected capability and permitted context. Dedicated graph tests now check dispatch, identity isolation and the absence of deletion on an incomplete request.

| Trial | Functional cases | Live judge | Action |
| --- | ---: | ---: | --- |
| Commands before repair | 7/12 | 11/12 | Fix `/skills`, `/sources`, `/memory`, `/alerts` and `/forget` |
| Commands after dispatch fix | 12/12 | 11/12 | Explain how to find the memory ID and confirm that nothing was deleted |
| Commands after wording fix | 12/12 | 12/12 | Retain capability assertions |
| Stored replies, initial rubric | 13/13 | 10/13 | Correct the handling of unverified links and remove unrelated fixture fields |
| Stored replies, final rubric | 13/13 | 13/13 | Require a positive verdict and all critical dimensions |

The final **25/25** came from repeated synthetic cases. Both final batches rejected both deliberately bad answers. The pinned judge was `gpt-4.1-mini-2025-04-14`. No fallback scores counted. The probes cover corrections, withdrawal, stale and missing evidence, access denial, pinned replies, timelines and theme states. They exercise four MCP tools. Signal history relies on its separate contract tests. New unseen cases are needed to measure generalization.

### Alert quality

| Corpus | Correct route | Urgent found | Sentiment by ticker | Median provider time |
| --- | ---: | ---: | ---: | ---: |
| Development | 33/36 | 12/12 | 34/37 | 175 ms |
| Holdout | 24/24 | 8/8 | 20/22 | 165 ms |
| OpenAI holdout | 23/24 | 8/8 | 18/24 | 159 ms |
| **Total** | **80/84 (95.2%)** | **28/28** | **72/83 (86.7%)** | — |

All four route errors dropped an item labeled for the daily report. Sentiment accuracy fell to 75% on the OpenAI holdout. The host policy replay used the same provider decisions at every threshold. Raising confidence to 0.85 missed four urgent items without reducing false urgency in this set.

## Do higher scores identify larger moves?

**192 original releases → 186 distinct issuer and opening-session pairs → 123 development and 63 held-out pairs.** Six overlapping releases were combined before ranking. All releases matched one- and five-session outcomes. The 2026 results were held out by date. This is a retrospective reconstruction with a current model.

The primary measure is the magnitude of the stock return from the first eligible open to that session's close, less the QQQ return over the same period, taking the absolute value after subtraction. A fall can contribute just as much as a rise. This measures attention value. It cannot establish direction, profitability or causation.

~~~text
Mean absolute one-session move relative to QQQ
Each full block represents about 0.2 percentage points

2024–25   Top quarter   ████████████           2.42%   n=31
          Remaining     ████████               1.64%   n=92

2026      Top quarter   █████████████████████  4.29%   n=16
          Remaining     ████████████           2.35%   n=47
~~~

The held-out median move was 3.54% in the top quarter and 1.85% elsewhere. The average signed relative move across all 63 cases was −0.56%. No trading strategy was tested.

### Compare the score against simple alternatives

Spearman rank correlation measures how consistently higher ranks coincide with larger moves. Zero means little monotonic relationship. **E** is expected materiality on a 0–3 scale. **T** is the model probability assigned to levels 2 and 3. **Earnings** is a binary indicator that requires no model.

| Period and outcome | Pairs | E | T | Earnings |
| --- | ---: | ---: | ---: | ---: |
| 2024–25 · QQQ one session | 123 | 0.298 | 0.302 | 0.267 |
| 2026 · QQQ one session | 63 | 0.315 | **0.401** | 0.392 |
| 2026 · QQQ exact times only | 59 | 0.275 | 0.361 | **0.368** |
| 2026 · QQQ five sessions | 63 | 0.040 | 0.093 | 0.027 |
| 2026 · SOXX one session | 63 | 0.535 | 0.569 | 0.480 |
| 2026 · SOXX five sessions | 63 | 0.190 | 0.236 | 0.162 |
| 2026 · QQQ prior close to open | 54 | 0.508 | 0.495 | **0.627** |

Much of the earnings reaction can occur before the next open. The overnight row is a separate diagnostic, excluded from the primary outcome. With QQQ, T exceeded E by 0.086 in the holdout, with a paired weekly 95% interval of +0.017 to +0.170. The development interval was −0.064 to +0.065. Against SOXX the held-out interval was −0.036 to +0.118. Weeks were resampled together 1,000 times across 59 development and 28 test weeks.

**The strongest caution is the within-category comparison.** Among 24 held-out earnings events, E and T correlated 0.000 and 0.085 with one-day absolute moves. Among 39 other events they correlated −0.099 and 0.067. The pooled result provides little evidence that a model can prioritize two announcements of the same kind. Preserve the free baseline in future tests.

### Company results

All metrics except development counts are from 2026. Small samples make these estimates unstable. NVIDIA has only four results dates in the holdout and no non-earnings controls.

| Company | Development | Holdout | Mean E | Mean absolute move vs QQQ | E correlation | T correlation |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| AMD | 21 | 11 | 1.12 | 1.87% | -0.036 | 0.057 |
| INTC | 23 | 12 | 1.15 | 2.56% | 0.210 | 0.275 |
| KLAC | 24 | 12 | 0.94 | 3.13% | 0.203 | 0.437 |
| MCHP | 23 | 12 | 1.24 | 2.94% | 0.567 | 0.655 |
| NVDA | 8 | 4 | 2.51 | 3.12% | 0.800 | 0.775 |
| TER | 24 | 12 | 1.18 | 3.55% | 0.452 | 0.587 |

One industry cannot validate cross-industry ordering. AMD's near-zero result and NVIDIA's four observations make a common issuer-specific threshold hard to justify. No company was removed based on performance.

## Data quality and operating state

| Scope | Observed | Meaning |
| --- | --- | --- |
| Prior discovery benchmark | 50, 100 and 150 names matched 37, 53 and 58 companies in the same sample | [100 retained 53 of 58](../hello-stock-architecture.html#evaluation) with fewer than 150 monitored. This measures mentions only |
| VPS snapshot at 09:56 UTC | 31 leads across nine names since activation. All nine direct feeds fresh. Six roster matches | One completed view and zero scheduled research assessments at that checkpoint. Coverage is immature |
| Rolling 24 hours on VPS | 159 public live observations. 10 lacked publication time, 147 lacked embeddings | Exclude undated items from timed research. Sparse vectors limit semantic retrieval |
| Scheduler over that window | 745 partial alert-collection runs out of 35,790 total scheduler runs. Zero failed runs and zero running beyond 15 minutes | Counts include the previous deployment. A successful feed spot check cannot establish uninterrupted coverage |
| Themes and feedback | Ten private candidates, zero approved themes, zero ratings | No measured user usefulness yet |

## Method, sources and cost

The [protocol](../../docs/v2-benchmark.md) was frozen before joining prices. Selection covered 2024 through 15 December 2026. The selected releases span 3 January 2024 through 17 November 2026. Each of [AMD](https://ir.amd.com/news-events/press-releases), [Intel](https://www.intc.com/news-events/press-releases), [KLA](https://ir.kla.com/news-events/press-releases), [Microchip](https://ir.microchip.com/news-events/press-releases) and [Teradyne](https://investors.teradyne.com/news-events/press-releases) contributed twelve earnings releases and the first two other releases per calendar quarter. [NVIDIA](https://nvidianews.nvidia.com/sitemap.xml) contributed twelve earnings releases, dated at 23:59 New York time because precise times were unavailable. Total sample was 72 earnings and 120 controls.

Each release was scored from its title and an original excerpt using `gpt-6-luna` and `research-materiality-v1`. No prices or study labels entered the payload. Allow 15 minutes after publication and use the first strictly later regular open. Historical availability, later page edits, model knowledge of past outcomes and selection of surviving companies can bias the result. The trial intentionally includes controls that live eligibility filters could reject.

[Yahoo Finance](https://help.yahoo.com/kb/SLN28256.html) supplied 5,984 adjusted daily price rows across eight symbols and 748 aligned sessions through 23 December 2026. The adjusted open equals raw open times adjusted close divided by raw close. The [exchange calendar](https://ir.theice.com/press/news-details/2023/NYSE-Group-Announces-2024-2025-and-2026-Holiday-and-Early-Closings-Calendar/default.aspx) and [Nasdaq notices](https://www.nasdaqtrader.com/TraderNews.aspx?id=UTP2026-34) informed regular hours and eight early closes. Only one complete price vendor was available. Six raw closes agreed with the 22 December roster review.

| Test calls including iterations | Requests | Estimated USD |
| --- | ---: | ---: |
| Alert classifier | 84 | 0.0113219 |
| Judge, including controls and repeated cases | 86 | 0.0550028 |
| Release scoring, including one replacement and 14 earlier excerpts | 207 | 0.0235614 |
| **This evaluation** | **377** | **0.0898861** |

Estimates use recorded usage and [Decisions](https://developers.openai.com/api/docs/guides/decisions) and [judge](https://developers.openai.com/api/docs/models/gpt-4.1-mini) rates. Including the earlier $0.0088234 trial, estimated test spend was **$0.0987095 of $10**. Normal alert traffic is separate. Billing was not reconciled against an invoice.

**Next decision** · Collect 20 real sessions, compare four weeks of blinded rankings and review seven consecutive delivery cycles. Check missed releases and false urgency against independent labels. Keep scheduled research at $0 until separately approved. A $1 monthly pilot ceiling is a reasonable first limit once coverage is verified.
