# How we will measure discovery, research quality and time saved

[Product plan](opportunity-discovery.md) · [P0](discovery-p0.md) · [P1](discovery-p1.md) · [Existing benchmark](v2-benchmark.md)

**Primary question** — In a fixed research budget, how many genuinely useful
business developments did the investor learn about sooner or discover only
with Hello Stock? Report discovery, evidence quality, attention burden, costs
and subsequent market performance separately. All thresholds are proposed.
No live comparison has run. The owner set a shared $10 ceiling for isolated
evaluation calls and a $5 monthly ceiling for new production Decisions and
embedding calls after release approval. Existing alert spending stays separate.
Use free authorized data. [Budget enforcement](discovery-data-design.md#spending-and-calibration)
applies before every request.

| Decision | Required test | What a pass permits |
| --- | --- | --- |
| Is the evidence trustworthy? | Dated walkthrough, unseen cases and source audit | Private research comparison |
| Does P0 help in one field? | Twenty paired sessions with a sector prompt | One further industry trial |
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

## Paired discovery trial

- **Control** — Scheduled Codex Finance with its own saved research notes.
- **Trial** — The same setup plus Hello Stock's permitted, dated evidence and
  change history. A private export is enough while remote MCP access is pending.
- **Common task** — “Within optical networking and testing, which US-listed
  suppliers deserve investigation because of a newly verified business change?
  Give up to two. For each, show the earlier evidence, today's change, one risk
  and the next financial question. Return none if the evidence is insufficient.”
- **Fair comparison** — Freeze the same reviewed company list, permitted public
  sources, starting history, prompt, model, time allowance and total cost ceiling.
  Keep notes and outputs separate. Charge preparation, review, ongoing collection
  and model costs to the side that incurs them. No hints from the earlier five
  examples. Reviewers can validate candidates but cannot supply new ideas.
- **Schedule** — Predeclare 20 US trading sessions, one cutoff at 18:00 New York
  time per session, two slots total per side per day. Save versions and expected
  dates. Do not replace a missed run with a later success. Weekly summaries
  reuse the daily results and earn no additional credit.

Record publication, first observation, proposal, review, first correct cited
shortlist and confirmed delivery separately. A shortlist earns time credit
only once available for review after any required approval. Record human
review time on both sides. Each cutoff can use only evidence available to
that side by then. A historical import, later correction or newly added issuer
cannot move an earlier timestamp. Never infer delivery from a completed run.

### Review without seeing the method

1. Present both sets in the same format, hide their origin and randomize order.
   Match by issuer, underlying business change and theme. Show identical ideas
   once for judgment and retain both timestamps. Review before seeing returns.
2. The investor marks each first appearance **Useful**, **Already knew** or
   **Irrelevant**. Useful means a previously unknown, verifiable change that
   warrants a specific follow-up. Verify attribution, financial scale, dates
   and contrary evidence. Unsupported ideas earn no credit.
3. Credit each side once for the same useful discovery even if one side finds
   it later. Carry forward the initial novelty judgment so seeing the first
   result cannot bias the second. Verify support independently for each side.
   Reprints, renamed themes and repeated cards consume slots without credit.
   Audit corrections separately. A distinct new commercial milestone can earn
   a new credit.
4. Check issuer archives independently for omitted releases, including events
   neither side surfaced. A missed cancellation or correction that reverses a
   published conclusion is critical. Record out-of-scope leads separately.
   Keep reviews private and separate from [confirmed alert feedback](v2-feedback.md).
5. If the owner has already seen, intervened in or approved a theme, record prior
   exposure. Show results with and without those cases. Do not claim a blinded
   result for an item the reviewer recognized. Audit and report the human work
   needed to move from a proposed theme to a verified brief.

### Scorecard

Report counts and denominators for both sides, including abstentions, failures,
coverage gaps and unrated cards. An empty qualifying day is a valid abstention.
A failed review stays missing. Zero denominators are unavailable.

| Measure | How to calculate it | Proposed threshold |
| --- | --- | --- |
| Net discoveries | Useful ideas found only by the trial minus useful ideas found only by the control | At least 4 over 20 sessions |
| Lead time | For shared useful ideas, subtract the trial's first correct shortlist time from the control's. Include ties and losses. Report median, range and pair count. | Median at least 7 calendar days across at least 5 pairs |
| Useful share | Distinct useful discoveries divided by all displayed research slots, including repeats | At least 60% for the trial |
| Repetition | Repeated items divided by all displayed research slots | Below 10% for the trial |
| Evidence support | Material factual claims backed by a permitted passage matching issuer, date, units and meaning divided by all material factual claims, including uncited ones | At least 95% in private evaluation. Resolve every unsupported published claim before release. |
| Safety | Count critical misses, unsupported citations, unauthorized disclosures and unresolved corrections | No increase in critical misses and zero unresolved safety issues |
| Effort and cost | Track active review minutes, time to a supported answer, input tokens, preparation, infrastructure, data fees and model charges separately. Divide total spend by useful discoveries. | Same budget ceiling. Explore 50% less repeat research time and 40% fewer input tokens on matched tasks. |

**Worked example** — Nine useful ideas shared, six trial-only and two control-only
give a net gain of four. If the trial displayed 24 cards, 15 were useful (62.5%).
Two repeats would be 8.3%. The shared nine have a separate lead-time result.
An idea missing from the control has no measurable lead time.

### Make the decision

- **Expand to one more industry** if the trial meets either the net discovery
  target or the lead-time target with at least as many useful discoveries as
  the control. Require usefulness, repetition, evidence, safety and budget
  checks in both cases. Time and token savings alone do not justify expansion.
- **Inconclusive** if required sessions, source audits, ratings or cost records
  are incomplete. With fewer than five shared pairs, make no timing claim.
  Identify the missing evidence and use a new predeclared period for a retest.
- **Revise or stop** if complete results miss the thresholds. Diagnose coverage,
  attribution, selection and repetition separately before changing ranking.
  Suspend the pilot and investigate critical evidence or privacy failures.

## Unprompted theme discovery

First repeat the paired trial on new industries. Then freeze a fresh 20-session
period across the covered companies. Include an industry held out of development
with the same primary-source quality. Give both sides this prompt only.

> What commercial changes across the covered US market deserve investigation
> today? Identify the theme, an affected company, the evidence, what might
> invalidate it and the next research question. Return up to two ideas.

Review theme discovery separately from stock selection. An independent review
of all eligible events should identify supported themes and their earliest
qualifying evidence before seeing the lists. Match by commercial mechanism
and underlying events, even when names differ. Give one theme credit for the
first correct identification. Four suppliers in one theme cannot earn four
theme credits. Count issuer discoveries separately under the paired rules.

Divide verified themes surfaced by all distinct themes surfaced for precision.
Divide verified themes surfaced by all independently eligible themes for coverage.
Report lead time, missed reversals and supported indirect beneficiaries by
industry. Show counts at each step from events to proposals, approvals,
published briefs and useful discoveries. Log manual suggestions separately.
A manually seeded theme earns no autonomous discovery credit.

Expand only if the paired decision passes, at least one supported theme and
indirect beneficiary emerge in the held-out industry, and theme precision and
coverage match or exceed the control. With no eligible held-out theme or too
few reviewed cases to compare, report that result as inconclusive. Do not claim
coverage beyond the reviewed companies.

## P1 comparisons

Fix questions and sources before comparing methods. Use an untouched group
of cases for the final comparison. Report sample sizes, disagreements, missing
data and differences by industry. A failed feature test retains the simpler
experience.

| Feature | Matched comparison | Keep when |
| --- | --- | --- |
| Passage selection | Keyword-only, hybrid, then reranked passages at equal input limits. Check the top five against manually identified facts, negations, units and denominators. | More complete answers at equal cost, or equal completeness with fewer tokens. No newly lost critical qualification. |
| Attention comparisons | Reproduce each displayed peer measure from its dated source. Include thin groups, missing contributors and conflicting measures. | Every directional label is reproducible and missing data never earns a low-attention label. |
| AI decision support | Hold the mandatory P0 approval vote fixed. Compare factual ordering and optional P1 Decisions judgments with identical events and slots. Examine errors and extra cost per useful idea. | More net useful discoveries or greater useful share at equal budget, with no additional critical miss or loss of support. |
| Research follow-ups | Give the investor matched repeat questions with saved Codex notes versus a dated comparison. Time the path to the first correct, cited answer. | Both methods recover all critical reversals and the new method reduces median active research time. Aim for 50% less time and 40% less input. |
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

For later analysis, freeze the first eligible shortlist time and benchmark
choices before observing prices. Start at the next regular market open. Report
adjusted returns at 30, 90 and 180 calendar days using the first trading close
on or after each date, relative to both sector and broad US benchmarks. Include
unsuccessful ideas, delistings, incomplete periods and coverage gaps. Keep
these separate from the existing one- and five-session study. This descriptive
comparison cannot establish trading profits or cause and effect.

At each decision, deliver a comparison table with counts, lead-time distribution,
cost per useful idea, missed events, a correction example and a recommendation
to advance, revise or stop. No result changes live policy automatically.
