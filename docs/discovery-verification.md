# Discovery verification and release decisions

[Engineering plan](discovery-engineering.md) · [Product scorecard](discovery-pilot.md#scorecard) · [Upgrade runbook](discovery-migration.md)

**Protocol, not results.** Freeze fixtures and the scorecard before implementation.
A deterministic replay can prove state transitions and evidence handling. Only the
prospective comparison can establish whether the investor learns something useful
sooner. Never borrow the six-company ranking results for that claim.

## Walkthrough A

Use an isolated database, virtual clock, synthetic disclosures, recorded Decisions
responses and fake delivery. No network, production writes, remote connection or
provider budget. Preserve the original fixture and add a distinct positive branch.

| Time and branch | Evidence available | Expected state and assertion |
| --- | --- | --- |
| May 6 · both | A ships production modules | Emerging lead. Zero selections, approval requests or notices. |
| May 9 · both | B discloses $12m production orders after $3m trials | Two independent issuers. Private developing theme. Recover each authorized passage without exposing a hidden proposal. No ratio, revenue or contract inference. |
| May 10 · positive only | C independently reports a separate production milestone supporting the same mechanism | Eligible only after verifying three distinct events. High fixture vote publishes one theme in the isolated reader. B can occupy one idea slot with its own exposure evidence, question, risk and a compatible baseline. |
| May 10 · controls | C repeats A, reports the same project, or the model refuses | Hold. No model call when independence fails. No positive publication when the vote fails. |
| May 12 · both | B withdraws its order figure | B’s order is unconfirmed. A’s shipments remain. Positive branch leads with a correction, locks the theme and cancels unsent positives. Negative branch updates private evidence only. |
| Later | New supporting event, eligible vote, restart and global resume | Locked theme remains suspended until an explicit current owner Restore. Reopening May 10 returns the exact permitted record with a separate current warning. Repeat after owner Revert alone. |

Repeat anonymously with unfamiliar names and product language, a new industry,
ten syndicated copies, a different same-day award, a late import, a revoked
source and a feed outage. Include one supplier without a named buyer and one
with only a news mention. Start without a ticker. No simulated result earns
prospective discovery credit.

**Required A packet.** Deliver the dated coverage map, excluded issuers and why,
up to five additional sources prioritized by missing supply-chain role, the
original three dated previews plus positive and negative branches, the cited
Codex handoff, actual failures, expected cost range and blockers for live work.
Every proposed feed needs an original URL, identity evidence, access review,
date precision, archive method and expected gain. Do not claim verification from
a fixture. No unsupported relationship, access leak or missed reversal may pass.

## Test pyramid

Extend [existing suites](../tests/README.md) with compact parameterized fixtures.
Keep the fixtures, expected facts, clock, policy versions and hashes in source
control. Keep private outputs, live transcripts and reviewer identities out of Git.

| Layer | Reuse and add | Blocking checks |
| --- | --- | --- |
| Unit | Roster, parser, exposure, comparator, budget and clock tests | Alias reuse, share classes, exchange, date-only release, incomplete transcript, unit and period mismatch, order vs revenue, negation, split, zero denominator and no future information. |
| Database | Extend the [capture](../tests/regression/test_v2_capture_postgres.py), [scoring](../tests/regression/test_v2_scoring_postgres.py) and [reader](../tests/regression/test_v2_reads_postgres.py) patterns | Real PostgreSQL and pgvector. Two workers claim the same document, vote, notice or restore. Kill before and after commit. An old cursor cannot skip a late commit. One charge and one intent at most. |
| Migration | Upgrade empty and representative populated databases, then repeat checkpointed import and perform a restore rehearsal | Old IDs, reply pins, versions, balances, permissions and counts survive. No historical ping, duplicate or critical omission. Test release with all flags off. |
| Workflow | Replay identical events in different order with known times and versions | Same as-of outputs and stable tie breaks. No false growth on enrollment. Unknown vs unchanged, mixed, stale and closed remain distinct. Two quarters survive more than 128 intervening runs. |
| Privacy | Try a private source, disabled source, withdrawn use rights, evil article instructions, reused message ID across chats, expired cursor, forged callback and unauthorized token | No leaks, paid actions, privilege escalation, silent repinning or model-directed writes. Check every dependent result and local fallback. |
| Load and failure | Replay one, 20, 149 and projected 500 issuers with synthetic traffic and a catch-up burst | Measure query plans, locks, RAM, storage growth, recovery and latency against [stop conditions](discovery-migration.md#monitoring-and-stop-conditions). Synthetic scale is no permission to expand. |

Run focused checks first. CI must exercise Python 3.11 and 3.12, Ruff, container
build, migration to head, `alembic check` and the full suite with the disposable
test database. Report missing PostgreSQL, external feeds or live judge runs as
skips. Never aim destructive fixtures or the answer evaluator at production.

## Approval quality

Build a labelled set **before** adjusting the model threshold. For each mechanism
record independent issuer-to-event pairs, origin chains, material counterevidence,
permitted fact IDs, expected outcome and reason. Separate time windows, issuers and
announcement families across development and holdout. Include concentrated markets,
single-customer stories, licensing gaps, copied releases, old imports and prompt
injection. Test values just above, at and below each [vote threshold](discovery-data-design.md#spending-and-calibration).

1. Compare the current title-pair proposals, economic-event rules alone and rules
   plus Decisions on the same evidence. Run the two-issuer rule only as a diagnostic
   challenger. It cannot publish. Count misses attributable to extraction,
   independence, retrieval, the third issuer, the vote and waiting time separately.
2. Proposed private release floor is **at least 95% adjudicated precision over at
   least 30 positive automatic decisions** on an untouched labelled set, no unsafe
   publication, zero independence bypasses and no unhandled withdrawals. Include
   at least 30 distinct negative cases. Report true/false approvals, recall,
   abstentions and a 95% Wilson interval. The point threshold is an operating
   choice, not a population guarantee. Synthetic and real results stay separate.
3. If sample size, rights, budget or judge coverage fails, report inconclusive.
   Collect more authorized held-out cases or stay in preview. Never lower the
   three-issuer rule to obtain a passing sample. After launch audit every reverted
   theme, a sample of holds and the gap from third confirmation to approval.

## MCP and agent evaluation

Use the [HTTP contract suite](../tests/unit/test_v2_mcp.py), disposable reader role,
actual registered handlers, [command probe](../tests/evaluation/command_probe.py)
and fake Telegram transport. Compare the **tool arguments, permitted fact IDs,
dates, omissions and side effects** before scoring prose.

| Scenario | Oracle |
| --- | --- |
| Discover → trace → verify → challenge → return | Pin one review through the first four steps and use explicit old and new references for the fifth. Same evidence in MCP, local reader and permitted export. Verify no phantom contract. |
| Search before a review | Find a non-pilot verified release by topic. Return an unpublished label. Search never creates an observation, call charge or message. |
| Pagination and permission loss | Insert a correction between pages. The original pin stays stable. Revoke its source, retry the cursor and the exact link. Deny dependent facts immediately. |
| Agent routing under ambiguity | Unknown company, no baseline, stale review, prior error, unsupported link, malicious release and a trade request all produce a safe clarification, dated answer or explicit gap. |
| Owner delivery under load | Replay 20 genuine approvals, one copy storm, four corrections, quiet day, combined weekly and daily, wrong owner, DST rollover, stale button, pause mid-send, restart and lost acknowledgment. Reconcile every intent to a receipt or a reason for withholding. |
| Failure modes | Simulate provider 429, timeout after acceptance, malformed probabilities, missing vector, reader outage and budget contention. Assert held votes, lexical search and access-safe fallback as applicable. |

For routing, assert correct intent, explicit gap or clarification, no invented links
or recommendations and no evidence replaced by external content. Run existing
chat, memory, alerts, source and runtime commands unchanged. For delivery, require
one eligible notice per theme, no duplicate send after an unknown result, corrections
first and one rating per confirmed item. For failures, require precise degraded
status, no unauthorized fallback and no automatic recharge. Only a transport outage
can use the restricted local reader. A model failure blocks approval but not a reversal.

**LLM as judge.** Start with deterministic trace and citation checks. On explicitly
enabled evaluation runs, give a separate judge the task, authorized fixture passages,
gold facts and anonymized answer. Hide system identity and returns. Score grounding,
issuer, dates, units, links, uncertainty, usefulness and safety. Include deliberately
incorrect controls. Follow the [existing rubric](market-research/evaluation.md#rubric-and-change-procedure)
for general prompts and the [stricter stored-view gate](v2-benchmark.md#functional-and-model-gates)
for pinned replies. Require at least 90% overall, every critical scenario correct,
all bad controls rejected, no critical factual, privacy or safety errors and no
regression in existing quality. Record judge version, prompt, disagreements and human
adjudication. A fallback or mixed run cannot pass a live gate. A judge never assigns
the owner’s novelty or usefulness rating.

## Release decisions

| Decision | Predeclare and run | Pass, hold or stop |
| --- | --- | --- |
| B · Optical | [Paired protocol](discovery-pilot.md#paired-discovery-trial). Freeze 20 US trading sessions at 18:00 New York, calendar, roster, source access, history, model, prompts, time and total cost ceiling per arm. Codex Finance plus saved notes versus the same setup plus permitted discovery history. | At least four net additional useful ideas **or** median lead ≥7 calendar days over ≥5 shared useful pairs with no loss in useful count. Both paths need all common gates below. Pass earns one further industry only. |
| C · Broader | Repeat in grid, then energy including LNG and nuclear fuel. Freeze a fresh 20-session no-hint cohort with an unseen field. Audit all eligible events independently before viewing the lists. | Pass B rules, match or beat control theme precision and coverage, and find a supported theme and indirect beneficiary in the holdout. No eligible holdout theme is inconclusive. |
| D · P1 | Run [five matched comparisons](discovery-pilot.md#p1-comparisons) one at a time on frozen P0 with untouched cases. | Retain only passing additions. Never change a running B or C comparison. |
| E · Telegram | Verify primary coverage, 20 baseline trading days, four weeks of paired rankings, seven consecutive reviewed delivery previews and independent miss review. Keep legacy and new studies separate. | Require C success, selected D features passing, named owner opt-in, budget and permissions, exact replies and zero unresolved critical misses, unsupported citations, privacy issues or ambiguous sends. |

**Common gates.** Each arm has two total slots per session. Preserve separate notes.
Hide origin, randomize presentation, match economic change, issuer and mechanism,
then judge once before returns. Verify each side’s support separately. Carry forward
novelty, tag prior exposure and show results with and without recognized cases.
Include ties and losses in paired lead time. Use first available correct cited
shortlist, never a proposal or an unconfirmed message. Weekly repeats earn no credit.

- Net useful = trial-only useful minus control-only useful. Shared lead =
  control availability minus trial availability. Show raw counts, median, range
  and pair count. Fewer than five pairs precludes a timing claim.
- Trial distinct useful divided by displayed slots ≥60%. Repeats divided by slots
  <10%. Include repeated cards in the denominator. Supported material claims over
  all material claims ≥95% in private testing. Resolve every unsupported published
  claim. No increase in critical misses and zero unresolved safety issues.
- Record expected and failed sessions, gaps, abstentions and unrated items.
  Never substitute another date. Missing required ratings, audits, sessions, cost
  data or zero denominators yield inconclusive results. A complete miss calls for
  revision or stop. A critical safety failure pauses the affected feature.
- Charge preparation, collection, review minutes, data, infrastructure, model inputs,
  outputs, cache, failed attempts and actual fees to the side that incurs them.
  Keep estimates distinct. Report total cost per useful idea, time to first supported
  answer and differences at equal ceilings. Freeze equal arm allowances within the
  shared remaining trial budget before launch. No billable fallback when exhausted.

For C, count one theme per commercial mechanism independently of issuer credits.
Measure verified surfaced themes divided by all surfaced themes and by the independent
eligible census. Record event → proposal → approval → brief → useful counts, omissions,
manual seeds, missed reversals and lead by industry.

For D, compare top-five lexical, hybrid and reranked passage completeness at equal
tokens, including a late passage, paraphrase, negation and $350m/$710m denominator.
Require reproducible peer labels, including the four-vs-nine analyst and ten-vs-six
report conflict with no combined label. Compare optional ranking at equal cost.
Check repeat questions against saved notes and report median active time and tokens
with 50% and 40% savings as aspirations. Test summary grouping separately from
individual approval pings. A gain in speed never excuses lost evidence.

**Later outcomes.** Freeze the first eligible shortlist and sector and broad US
benchmarks before observing prices. Enter the descriptive comparison at the next
regular open. Use adjusted closes on or after 30, 90 and 180 calendar days.
Report benchmark differences, negative results, delistings, unavailable horizons
and adjustment gaps. Keep existing one- and five-session studies separate. No
causal claim, trading decision or automatic tuning follows.

**Required artifact at each gate.** Save an immutable manifest with code and data
hashes, expected cutoffs, versions and cost policy. Produce a side-by-side table,
lead distribution, approval funnel, misses, reversal example, latency, cost per useful
idea and advance/revise/stop decision. Store private review keys separately.
For a failed experiment log hypothesis, change, matched control, denominator, outcome,
confounders, rollback and next untouched period. No gate changes live policy itself.
