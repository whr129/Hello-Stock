# Theme regression, market outcomes and continuous evaluation

Use the [component scorecard](discovery-evaluation.md) to choose the frozen
report policy before the owner trial. [Offline scorer](../tests/evaluation/discovery/README.md)

[Product plan](opportunity-discovery.md) · [P0](discovery-p0.md) · [P1](discovery-p1.md) · [Existing benchmark](v2-benchmark.md)

**Primary question** — Does Hello Stock find supported business trends promptly,
keep their evidence correct and identify companies whose later results and
market performance support the original thesis? Measure evidence quality,
discovery, usefulness and subsequent outcomes. Use an independent event census
and internal baselines. Codex remains an optional research client. It is no
longer an evaluation comparator. All thresholds are proposed. No live theme
outcome study has run. The owner set a shared $10 ceiling for isolated
evaluation calls. After release approval, all new discovery calls share one
$5 monthly ceiling, including generative proposals, optional extraction,
Decisions, embeddings and ranking C. Existing alert spending stays separate.
Use free authorized data. [Budget enforcement](discovery-data-design.md#spending-and-calibration)
applies before every request.

| Decision | Required test | What a pass permits |
| --- | --- | --- |
| Is the evidence trustworthy? | Dated walkthrough, unseen cases and source audit | Private research comparison |
| Can P0 tell a rewrite from a different order? | [Dedup D benchmark](discovery-verification.md#p0-deduplication-benchmark) on unseen stories | Freeze the matching policy before the prospective trial |
| Does ranking C improve on B? | [Paired shortlist test](discovery-verification.md#ranking-b-and-c) on held-out days and weeks | Enable C per passing skill only. Keep deterministic B as fallback. |
| Does P0 help in one field? | Twenty sessions checked against an independent theme census | One further industry trial |
| Can it discover the theme itself? | New period, several industries, no sector or ticker hints | Staged expansion across reviewed sources |
| Does each P1 addition earn its cost? | Compare one change at a time against frozen P0 | Retain, modify or remove that feature |
| Should the investor receive messages? | Private previews, safety checks and owner review | Separate opt-in decision |

## Evidence readiness

Before spending or sending, test the [first milestone](opportunity-discovery.md#first-engineering-milestone)
and a second unfamiliar example. Include a false lead with many reprints, a
real supplier without a named buyer, an unsupported supplier, a revoked source,
a correction, an old import and an outage. Reconcile each eligible issuer
against its original publication archive. Record missing releases, duplicates,
wrong matches, correction delays and publication-to-capture median and p95.

Historical tests establish whether a fact was retrievable. Only evidence known
by the cutoff can establish timely discovery. Use the five previous stocks as
development examples only. Do not select the final roster, queries or model
based on recovering them. Freeze a fresh test period and record calendar,
roster, source eligibility, baseline coverage, versions and budget.

### P0 hybrid deduplication

Choose **Dedup D** for P0. Compare it with exact and rewrite rules, text
retrieval alone and vectors alone. Score finding a match separately from
deciding to merge. Require fewer missed duplicates than the text baseline,
no loss of merge precision, no critical false merges or lost corrections,
and acceptable latency, storage and cost under the [benchmark](discovery-verification.md#p0-deduplication-benchmark).
Record the matching version and fallback rate. An inconclusive result keeps
the change in shadow and does not qualify the prospective trial.

**Dedup E** adds a Decisions opinion for ambiguous pairs. Defer it to a
[future comparison](discovery-verification.md#future-improvement-dedup-e).
These letters identify matching methods independently of release milestones.

## Theme regression and historical replay

Keep a frozen corpus of dated events, expected theme states, independent support,
company relationships and exact citations. Replay it after every parser, dedup,
model, prompt or ranking change. Run the previous accepted version and challenger
against the same inputs. Exercise holds, approvals, duplicate stories, renamed
themes, withdrawals, owner Revert and explicit Restore. Require the existing
[approval and correction gates](discovery-verification.md#approval-quality).

Use historical releases for a second, chronological test. Reveal each revision
only at its recorded usable time. Freeze the company set and discovery policy
before joining prices. Score missed themes against an independently reviewed
census, including developments neither system version found. Keep historical
model hindsight and incomplete source archives visible as limitations.

## Prospective discovery trial

- **Scope** — Start with 12–20 optical issuers from the reviewed roster. Freeze
  source rights, source intervals, policy versions, prompts and budget before
  collecting credited observations.
- **Task** — Find verified commercial changes, a supported company relationship,
  the changed assumption, contrary evidence and the next research question.
  Return up to two daily ideas. A complete quiet day can return none.
- **Schedule** — Run 20 US trading sessions with a fixed 18:00 New York cutoff.
  Retain every expected session, including failed and incomplete runs. Weekly
  summaries add no new discovery credit for the same development.
- **Reference** — Independently audit all eligible releases and mechanisms.
  Record their first evidence, earliest complete eligibility, correct approval
  time and first cited report. Reviewers validate proposals and audit misses
  without supplying hints to the discovery model.
- **Internal comparisons** — Keep ranking B versus C and each P1 challenger
  on the same frozen inputs. The pilot may use B while C lacks enough independent
  comparisons. A model or policy change starts a separately versioned cohort.

### Review before market outcomes

1. Review the evidence and label themes before seeing subsequent prices. Match
   by business mechanism, direction, period and underlying events. Give each
   mechanism one discovery credit regardless of how many companies participate.
2. The investor marks a first appearance **Useful**, **Already knew** or
   **Irrelevant**. Useful requires a previously unknown, verifiable development
   worth a specific follow-up. Keep prior exposure visible and never infer a
   rating from silence.
3. Reprints, renamed themes and repeated cards consume slots without fresh
   credit. A distinct commercial milestone may earn new credit. Audit
   corrections independently of selection slots.
4. Record missing releases, overlooked eligible themes and unsupported links.
   A missed cancellation that reverses a published claim is critical. Keep
   judgments private and separate from [alert feedback](v2-feedback.md).

### Scorecard

[Score the 20-session pilot offline](../tests/evaluation/discovery/pilot/README.md)
against its predeclared calendar and separate audit. Keep the approval benchmark,
miss review and release decision independent.

Show counts and denominators, including abstentions, failures, coverage gaps
and unrated cards. A complete quiet period is valid. Missing data and zero
eligible cases make the corresponding metric unavailable.

| Measure | How to calculate it | Proposed threshold |
| --- | --- | --- |
| Theme precision and recall | Valid themes / all surfaced themes, and surfaced eligible themes / independent eligible census | Pass the [approval quality gates](discovery-verification.md#approval-quality). No lost correction or independence bypass. Report misses against the accepted version. |
| Detection lag | Correct approval time minus earliest complete evidence eligibility | Report median, p95 and missing approvals. Target the next eligible proposal batch. No claim of timeliness from backdated imports. |
| Useful share | Distinct useful discoveries / all displayed research slots, including repeats | At least 60% |
| Repetition | Repeated items / all displayed research slots | Below 10% |
| Evidence support | Supported material claims / all material claims, including uncited claims | At least 95% in private evaluation. Resolve unsupported published claims before release. |
| Safety | Critical misses, incorrect citations, unauthorized disclosures and unresolved reversals | Zero unresolved critical failures |
| Effort and cost | Human review time, tokens, preparation, collection, model and infrastructure cost | Stay within the shared ceilings. Report cost per useful discovery with unknown bills explicit. |
| Business confirmation | Predeclared milestones subsequently confirmed, contradicted or still unresolved | Show all three counts by mature cohort. Lack of a later disclosure stays unresolved. |
| Market confirmation | Signed theme-basket return relative to frozen sector and broad US benchmarks | Show hit rates, mean, median, uncertainty and price coverage at each mature horizon. No fixed return threshold is claimed before calibration. |

### Make the decision

- **Expand to one more industry** after a complete 20-session pilot passes
  usefulness, repetition, evidence, safety, budget and approval quality gates.
  Preserve the independently audited misses and the regression comparison.
- **Inconclusive** when required sessions, labels, source coverage, costs or
  qualifying theme samples are insufficient. Collect the missing evidence.
  An immature price horizon is pending and contributes no outcome hit or miss.
- **Revise or stop** when complete results fail their frozen requirements.
  Diagnose collection, attribution, grouping and selection before changing
  parameters. A safety failure suspends the affected path. No metric changes
  live policy automatically.

## Unprompted theme discovery

Repeat on new industries, then use a fresh 20-session period across the covered
roster with one industry held out of development. Supply no sector, theme or
ticker hints. Independently audit eligible mechanisms before looking at outputs.
Count one theme per commercial mechanism and issuer discoveries separately.

Report event → proposal → eligible → approved → surfaced → useful counts,
detection lag, missed reversals and supported indirect beneficiaries by industry.
Manual seeds earn no autonomous discovery credit. Expand only after the pilot
and approval gates pass and a supported theme and indirect beneficiary emerge
in the unseen industry. Missing qualifying examples leave the result inconclusive.

## P1 comparisons

Fix questions and sources before comparing methods. Use an untouched group
of cases for the final comparison. Report sample sizes, disagreements, missing
data and differences by industry. A failed feature test retains the simpler
experience.

| Feature | Matched comparison | Keep when |
| --- | --- | --- |
| Passage selection | Keep P0 event groups fixed. Compare keyword-only, hybrid, then reranked passages at equal input limits. Check the top five against manually identified facts, negations, units and denominators. | More complete answers at equal cost, or equal completeness with fewer tokens. No newly lost critical qualification. |
| Attention comparisons | Reproduce each displayed peer measure from its dated source. Include thin groups, missing contributors and conflicting measures. | Every directional label is reproducible and missing data never earns a low-attention label. |
| Decision support | Hold the approved themes, selected cases, ordering and slots fixed. Compare the P0 reasons with seven evidence-linked P1 dimensions. | More correct explanations of selection and the strongest alternative at equal budget, with no new unsupported claim or critical miss. |
| Research follow-ups | Give the investor matched repeat questions through existing timeline navigation versus the new dated comparison. Time the path to the first correct, cited answer. | Both methods recover all critical reversals and the new method reduces median active research time. Aim for 50% less time and 40% less input. |
| Notifications | Replay grouped summaries against ungrouped summaries. Separately replay 20 distinct approvals, duplicated releases, a pause and a reversal. Count interruptions and delay across channels. | Fewer summary interruptions or repeats. One notice per eligible new theme when enabled, no low-confidence or duplicate notices, no unauthorized messages and no missed critical correction. |

Test a withdrawal and an owner veto separately. Both must survive new
evidence, a renamed candidate, restart and general resume until an explicit
owner restoration with qualifying evidence. There is no daily research
message ceiling. Measure approval precision, false
merges and splits, owner reversals and messages per day separately from the
two-slot shortlist. An approval or ping alone earns no discovery credit.
Compare automatic and manual decisions on the same frozen evidence before
release. A manual seed still earns no autonomous credit.

Record actual input and output tokens, cache usage where available, paid
requests, failed attempts and human minutes. Separate measured bills from
estimates, infrastructure and data subscriptions. Unknown costs stay unknown.
A shorter passage or fewer model calls alone cannot establish a lower bill.

## Delivery and longer-term outcomes

Require [verified issuer evidence, 20 baseline trading days, four weeks of paired
rankings and seven consecutive reviewed delivery cycles](architecture.md#release-checks)
with [independent review of misses and delivery safety](v2-benchmark.md#prospective-review).
Keep the [existing six-company audit](v2-replay.md#prospective-audit) separate.
Before enabling any research delivery, confirm the recipient, opt-in, budget,
access, exact replies and handling of failed or ambiguous sends. Require zero
unresolved critical misses, unsupported citations, privacy incidents or ambiguous
sends. Pause the affected feature if a safety check fails. Preserve permitted
evidence and investigate before resuming.

Freeze each theme's approval time, business direction, supported beneficiary
basket, weights and benchmark choices before observing outcomes. Use an
equal-weight basket and the next regular market open strictly after approval.
Measure adjusted returns at 30, 90 and 180 calendar days after approval, using
the first trading close on or after each target date. Report signed relative
returns against both the sector and broad US benchmark. Define direction and
any mixed exposures before observation. Preserve unsuccessful ideas, suspended
themes, delistings and all original basket members. Missing or incomparable
prices are gaps. No mature horizon means pending.

Check the commercial thesis against later disclosures alongside price outcomes.
Report supporting milestones, contradictions and unresolved claims. Market
outperformance alone cannot establish that the economic explanation was correct.
Keep historical reconstruction, live approved themes and the existing one- and
five-session study in separately labelled cohorts.

**Continuous evaluation** follows the [monitoring design](discovery-monitoring.md).
Run deterministic regression checks on every change, update maturity and data
coverage after market sessions, and review weekly quality and monthly outcomes.
After delivery opt-in, include a compact quality section in the weekly Telegram
summary. Add the monthly mature-cohort results to the first weekly summary after
month end. Each report shows its cutoff, counts, missing data, selected policy,
changes since the prior period and a link or follow-up path to evidence.

At every gate, record the version, census, detection-lag distribution, cost per
useful idea, missed events, correction example, mature outcome tables and the
advance, revise or stop decision. A new evaluation result cannot change the
live formula or enable a paid call or send by itself.
