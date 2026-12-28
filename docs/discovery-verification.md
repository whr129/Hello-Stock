# Discovery verification and release decisions

[Engineering plan](discovery-engineering.md) · [Product scorecard](discovery-pilot.md#scorecard) · [Upgrade runbook](discovery-migration.md)

See the [evaluation framework](discovery-evaluation.md) for current baseline
results, measurement definitions and proposed thresholds. The [offline scorer](../tests/evaluation/discovery/README.md)
accepts frozen observations for themes, daily and weekly ranking, MCP and skills.

**Release protocol.** Freeze fixtures and the scorecard before implementation.
A deterministic replay can prove state transitions and evidence handling.
The prospective trial measures detection lag and usefulness. Keep the six-company
ranking results separate from the [theme price study](discovery-monitoring.md).

## Walkthrough A

Use an isolated database, virtual clock, synthetic disclosures, fixture vectors,
recorded proposals and Decisions responses, and fake delivery.
No network, production writes, remote connection or
provider budget. Preserve the original fixture and add a distinct positive branch.

| Time and branch | Evidence available | Expected state and assertion |
| --- | --- | --- |
| May 6 · both | A ships production modules | One supporting issuer. Private candidate only. Zero selections, approval requests or notices. |
| May 9 · both | B discloses $12m production orders after $3m trials | Two independent issuers. Still a private candidate. Recover each authorized passage without exposing a hidden proposal. No ratio, revenue or contract inference. |
| May 10 · positive only | C independently reports a separate production milestone supporting the same mechanism | Eligible only after verifying three distinct events. High fixture vote publishes one theme in the isolated reader. B can occupy one idea slot with its own exposure evidence, question, risk and a compatible baseline. |
| May 10 · controls | C repeats A, reports the same project, or the model refuses | Hold. No approval call when independence fails. No positive publication when the vote fails. |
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
| Coverage and headlines | Extend the [headline regressions](../tests/regression/test_v2_headlines_postgres.py) with a two-status roster | Nine approved and 91 discovery-only fixtures sum to 100. Moving one after source review gives 10 and 90. Earlier coverage stays frozen. Changing test samples cannot change polling. A bare lead cannot create an event, paid call or ping. Admitted publisher articles must remain attributed and cannot count toward the three primary disclosures. |
| Database | Extend the [capture](../tests/regression/test_v2_capture_postgres.py), [scoring](../tests/regression/test_v2_scoring_postgres.py) and [reader](../tests/regression/test_v2_reads_postgres.py) patterns | Real PostgreSQL and pgvector. Two workers claim the same document, vote, notice or restore. Kill before and after commit. An old cursor cannot skip a late commit. One charge and one intent at most. |
| Migration | Upgrade empty and representative populated databases, then repeat checkpointed import and perform a restore rehearsal | Old IDs, reply pins, versions, balances, permissions and counts survive. No historical ping, duplicate or critical omission. Test release with all flags off. |
| Workflow | Replay identical events in different order with known times and versions | Same as-of outputs and stable tie breaks. No false growth on enrollment. Unknown vs unchanged, mixed, stale and closed remain distinct. Two quarters survive more than 128 intervening runs. |
| Privacy | Try a private source, disabled source, withdrawn use rights, evil article instructions, reused message ID across chats, expired cursor, forged callback and unauthorized token | No leaks, paid actions, privilege escalation, silent repinning or model-directed writes. Check every dependent result and local fallback. |
| Load and failure | Replay one, 20, 149 and projected 500 issuers with synthetic traffic and a catch-up burst | Measure query plans, locks, RAM, storage growth, recovery and latency against [stop conditions](discovery-migration.md#monitoring-and-stop-conditions). Synthetic scale is no permission to expand. |

Run focused checks first. CI must build the container and run Ruff, migrations
to head, `alembic check` and the full suite on Python 3.12 with the disposable
test database. Report missing PostgreSQL, external feeds or live judge runs as
skips. Never aim destructive fixtures or the answer evaluator at production.

## P0 deduplication benchmark

**Selected method · Dedup D.** Run this comparison before the prospective discovery
trial. Method letters here identify duplicate matching strategies. Release
milestones use a separate sequence.

| Method | Candidate retrieval | How to decide |
| --- | --- | --- |
| A · Current baseline | Existing identifiers, hashes and narrow rewrite matches | Replay V2 behavior unchanged |
| B · Text | PostgreSQL full-text search | Structured event rules |
| C · Vector | pgvector cosine similarity | Same rules |
| **D · P0 hybrid** | Fuse full-text and vector rankings | Same rules, no model arbitration |

All arms preserve exact identity and correction checks. For B–D use identical
extracted fields, permissions, time cutoffs and shortlist size K. For C and D
use the same embedding model and recorded availability. Exclude direct ID
matches from retrieval metrics and include them in end-to-end results.

**Dataset.** Label reporting origin, commercial event ID and relationship
(copy, independent account, update, distinct or unresolved). Include cross-site
paraphrases, hard negatives and reversals. Keep each original and its revisions
and copies together in one split. Tune K and any similarity cutoffs on development
data only. Freeze the policy and evaluate once on unseen, later event families.
Report real and synthetic cases separately. Fixture vectors test wiring only.

| Measure | Calculation |
| --- | --- |
| Candidate recall at K | Eligible queries with a true prior match in the shortlist divided by queries with a known prior match |
| Merge precision and recall | Correct same-event pairs divided by merged pairs and by all labelled same-event pairs, respectively. Include missed retrievals and abstentions in recall. |
| Failure counts | False merges, missed duplicates, wrong origin counts, missed updates, extra issuer votes, lost citations and duplicate charges or notices |
| Operating cost | Median and p95 matching time, p95 alert delay, vector and index bytes, cache hits, fallback frequency and embedding cost per 1,000 articles |

**Advance D** only if it misses fewer duplicates than B without lower merge
precision and passes the cases below. Require zero false merges of distinct
labelled orders, lost corrections, lost permitted citations, false independent
votes or duplicate notices. Report counts and denominators. Unresolved pairs
must stay separate without extra credit. Missing denominators or inadequate
real coverage are inconclusive. Keep D in shadow if a check fails.

Predeclare latency and storage limits from the [VPS operating constraints](discovery-migration.md#monitoring-and-stop-conditions).
Allow at most 10% regression in urgent alert p95 under matched load. Charge
evaluation to the remaining shared $10 and project total discovery cost under
the $5 monthly ceiling before release. Report fallback runs separately.

### Run the four matching methods

Run the [frozen controls](../tests/unit/test_discovery_derivation_benchmark.py)
from the repository root. The Python run uses a lexical approximation. Set
`NEWS_AGENT_TEST_DATABASE_URL` for a [disposable migrated PostgreSQL database](../tests/README.md)
to include the read-only full-text and pgvector run.

```bash
PYTHONPATH=src .venv/bin/pytest -qs tests/unit/test_discovery_derivation_benchmark.py
```

Both backends reproduced these **synthetic** results at K = 10. Each of 14
queries had one reviewed prior and 12 distractors. Seven queried the same
commitment, four were distinct and three were unresolved. Four same-event
pairs qualified for direct matching, including both updates.

| Method | Candidates found | Links correct / predicted | Links correct / expected | Updates preserved |
| --- | ---: | ---: | ---: | ---: |
| A · Direct and V2 keys | 0/3 | 4/4 | 4/7 | 2/2 |
| B · Text | 2/3 | 6/6 | 6/7 | 2/2 |
| C · Vector | 2/3 | 6/6 | 6/7 | 2/2 |
| D · Hybrid | 3/3 | 7/7 | 7/7 | 2/2 |

B missed the paraphrase. C lacked one query vector. D recovered that case
using text. No method joined a distinct or unresolved pair. A has no
ranked shortlist. Hand-authored vectors and known commitments limit what
this comparison can establish.

For a new recording use the [comparison API](../src/news_agent/evaluation/discovery/dedup.py)
in an isolated environment. Freeze the input and label hashes independently.
Keep the private packets and reviewer notes out of Git.

1. For each incoming [Record](../src/news_agent/discovery/dedup.py) build a
   `Packet(incoming, tuple(history))` with 1–500 unique, authorized prior
   anchors at that cutoff. Use opaque keys. Verify rights before each run,
   including embedding permissions. Preserve actual model names and vector
   availability times. A vector dated before its own passage invalidates the
   pack. Only use identifiers observable from the passages.
2. Independently adjudicate each query. Use
   `Label(query, relation, prior, direct=False)` for a canonical prior and
   `copy`, `same` (independent account), `update` or `conflict`. Mark
   `direct=True` for a complete normalized body match or a shared scoped
   order ID. A period mismatch can still lose the update. That miss counts
   against end-to-end recall and stays outside candidate recall. Use
   `Label(query, "distinct")` or `Label(query, "unresolved")` when no link
   is justified. Reject an incomplete census or missing anchor.
3. Pass the two lists to `compare(packets, labels, dataset="development", conn=conn, k=10)`.
   Supply a SQLAlchemy connection in a read-only transaction on isolated
   pgvector with SQL logging off and hidden parameters. Freeze K and code
   before the later `holdout`. Each matcher receives only the query and its
   full history. The report contains aggregates.

`arms` includes every query. `complete_vectors` and `vector_gaps` split
the same queries across all methods. One unavailable prior vector marks
a gap even if another vector was usable. `hybrid_fallback` is the subset
where D actually fell back. Never add these rows twice. A wrong anchor incurs
both a false merge and a miss. A correct link can still lose an update
or confuse a copy with independent coverage. Undefined rates remain null.
Durations cover the matcher call only. The output is always diagnostic.
Measure downstream citations, votes, alerts, load and cost separately before
any promotion.

### Cross-publisher capture diagnostic

Pass a `shadow` list to the [isolated writer](../src/news_agent/discovery/writer.py)
to compare the latest known revision of each commitment across reviewed
sources for the same verified issuer, product and period. Reversals with an
exact scoped ID can surface a [period conflict](discovery-data-design.md#corrections)
for review without any automatic pair match. An unbound publisher
stays within its own policy. A matching name, origin or order number never
establishes issuer identity. Keep general reporting outside primary coverage.

Both the original grant and the source's current grant must permit the text,
including its full excerpt length. A change of publisher, host, path or issuer
excludes the older source. Recheck stored URLs with the same parser used at
capture before counting anchors. Reject malformed URLs, paths that escape the
allowed directory, query strings and fragments. Require precise publication and
observation times, exclude imports and reprints as anchors, and never substitute
an older revision when the latest is withdrawn or inaccessible. Use vectors
only with compatible models, extraction, timestamps and embedding rights on
both sides.

The [PostgreSQL cases](../tests/regression/test_discovery_cross_source_postgres.py)
use fictional publishers and recorded vectors. The diagnostic checks exact IDs
first within a pool of up to 500 anchors, prioritizes the incoming commitment
and flags truncation. The writer still requires an explicit commitment ID.
Hybrid retrieval can surface a paraphrase but cannot override a different ID.
These tests give no holdout result for unidentified deals or buyer–seller
linkage. Shadow output changes no event decisions, issuer credit or delivery.

### Future improvement (Dedup E)

If D leaves a recurring class of ambiguous pairs, compare **D plus a Decisions
opinion** against frozen D on a fresh holdout. Send only permitted unresolved
pairs in shadow. Measure additional correct matches, new errors, abstentions,
latency and cost. No automated merges, budget allocation or dependency on E
in P0 or P1. A future rollout requires a separate decision.

## Deduplication and proposal tests

Replay the [same inputs](discovery-data-design.md#deduplication) in different
arrival orders, twice and with concurrent workers. Compare results at the same
cutoff. Preserve actual observation times and permitted citations.

| Input | Expected outcome |
| --- | --- |
| Identical poll, timestamp edit, truncated matching prefix | No extra business milestone. A prefix alone cannot merge articles. |
| A release, ten reprints and one independent account of the same order | One commitment. Preserve citations and distinguish two reporting origins. No extra approval credit. |
| Low word overlap across two publishers, same disclosed order details | Retrieve the earlier event through hybrid search and verify the commitment before linking. Keep both citations. |
| High vector similarity but opposite action, different period or different buyer | Similarity cannot merge separate deals or erase a cancellation. Check the exact commitment before applying an update. |
| Missing, stale, incompatible or revoked vector | Record fallback. Use permitted exact and text evidence only. A later vector must not change an earlier pinned answer. |
| Two order IDs with identical wording, issuer and date | Two events. One issuer can contribute at most one vote. |
| Conflicting quantities | Without a clear link, preserve both accounts and withhold extra credit. For one identified order, keep the event and flag only the disputed quantity. |
| New article corrects one field, then cancels the order | One event with revisions. Earlier values stay reproducible. Cancellation is active evidence. |
| Withdraw one cited field, then retract the entire claim | Hide the affected field first. Withdraw the event when unsupported. Immediately suspend any approval that used the withdrawn evidence. |
| Split an incorrect merge, rename a suspended theme, replay weekly | Recompute affected evidence. No suspension bypass, repeat charge for unchanged inputs or duplicate first notice. |
| Invented event reference, contradictory source or hostile article text | Reject the unsupported proposal. No approval or tool invocation from article text. |

Test optional structured extraction
against rules on the same complex passages for supported fields, omissions,
incorrect quantities, latency and cost. Keep it off without a measured benefit.

## Approval quality

Build a labelled set **before** adjusting the model threshold. For each mechanism
record independent issuer-to-event pairs, origin chains, material counterevidence,
permitted field citations, expected outcome and reason. Separate time windows, issuers and
announcement families across development and holdout. Include concentrated markets,
single-customer stories, licensing gaps, copied releases, old imports and prompt
injection. Test values just above, at and below each [vote threshold](discovery-data-design.md#spending-and-calibration).

1. Compare V2 title pairs, local event grouping and LLM proposals on identical
   evidence. Hold the independence checks and Decisions vote constant for
   eligible proposals. Evaluate proposal recall separately from approval precision.
   Record misses from extraction, matching, generation, waiting, independence
   and voting. The two-issuer variant is diagnostic only. Test no-result batches,
   provider outages and unchanged retries against the shared cost ceiling.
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

## Ranking B and C

Use the [proposed minimum samples, effect size and uncertainty rule](discovery-evaluation.md#ranking-b-versus-c)
for the first paired benchmark. Change them only before sealing the holdout.

This comparison selects a report policy before the private trial. It is
independent of the optical and broader product trials, also called B and C.
Start offline with recorded model responses. Reserve live calls for an
authorized evaluation within the [shared limit](discovery-data-design.md#spending-and-calibration).

1. **Freeze inputs.** Separate development and unseen periods by underlying
   event. Predeclare the minimum sample, meaningful improvement, uncertainty
   method, cost and latency ceilings. Freeze the usable data, exact read pins,
   rights, comparison windows, owner repeat history, skill digests and B version.
   Include quiet days, sparse sectors, withdrawals and incompatible measures.
2. **Measure retrieval.** Build an independent eligible census before viewing
   rankings. Record recall at ten, excluded cases and repeat suppression.
   A useful case missing from the shortlist is a retrieval miss in both arms.
3. **Compare selection.** Reuse the same ordered candidates and permitted
   evidence for both arms. B takes the first eligible items. C chooses within
   that list. Blind the reviewer to the method, record useful items and
   omissions, and score before viewing market outcomes. Measure daily precision
   at two, [nDCG at two](../src/news_agent/v2/ranking.py), weekly useful share
   at five, repeat rate, abstentions, correction recall, cost and p95 latency.
   Report denominators and unfilled slots. No eligible case means unavailable
   ranking quality. Score correct abstentions separately.
4. **Decide by skill.** Require the predeclared improvement on unseen cases
   in daily nDCG or weekly useful share for the respective skill. Require no
   loss of useful count, correction recall or grounding, no extra critical
   miss, and compliance with cost and latency limits. Show sample size and
   uncertainty. Report C successes separately from the deployed mix including
   B fallbacks and their reasons. No credit to C for a B answer. Retain B on
   a tie, insufficient evidence, any critical failure or an unknown cost.

## MCP and agent evaluation

Use the [HTTP contract suite](../tests/unit/test_v2_mcp.py), disposable reader role,
actual registered handlers, [command probe](../tests/evaluation/command_probe.py)
and fake Telegram transport. Compare the **tool arguments, permitted event fields and
passage references, dates, omissions and side effects** before scoring prose.

| Scenario | Oracle |
| --- | --- |
| Discover → trace → verify → challenge → return | Carry one `read_pin` through the first four steps. Compare explicit boundaries for the fifth. Match permitted citations across MCP, restricted local reads and export. Verify no phantom contract. |
| No snapshot or prior report | Remove projection grants. Exercise all seven tools and five skills with an empty archive, then with unrelated runs. Identical authorized evidence and B results. Find a verified release outside the pilot by topic. No refresh, write, charge or send by MCP. |
| Time and private state | Insert a late approval and backfill between calls. Reject a changed or expired cursor. Keep the original pin stable. Verify DST, explicit dates, a first view, old V2 replies and on-demand reads between scheduled sends. Only a compatible confirmed delivery advances its baseline. |
| Ranking and corrections | Verify deterministic ties, incomparable scale, missing scores, thinning coverage and negative momentum. Withdraw a delivered theme outside the ten. Show its correction first. Suppress ten repeats and recover rank eleven. A fifth call with work pending produces a partial result. |
| Skill and policy boundaries | Check all five files, digests and read-only profiles in the built image. Match scheduled and requested B results at equal scope, baseline and cutoff. Deny unknown skills, altered digests, extra tools, injected instructions and over-budget calls. No read of chat or owner data through MCP. |
| Deployment and recovery | Run the [controller checks](discovery-migration.md#production-deployment-for-each-release) with each blocked and cleared state. Race old and new theme writers, an approval against Revert and a restart against an unconfirmed send. Verify one writer, durable vetoes and no duplicate delivery. |
| C selection and fallback | Inject an outside ID, changed amount, false citation, suppressed reversal, timeout and exhausted budget. Require B on the same authorized data. Honor valid abstention. Denial or incomplete evidence never permits bypass. |
| Pagination and permission loss | Insert a correction between pages. The original pin stays stable. Revoke its source, retry the cursor and the exact link. Deny dependent facts immediately. |
| Agent routing under ambiguity | Unknown company, no baseline, stale evidence, prior error, unsupported link, malicious release and a trade request all produce a safe clarification, dated answer or explicit gap. |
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
| B · Optical | Pass the [deduplication benchmark](#p0-deduplication-benchmark). Run the [prospective protocol](discovery-pilot.md#prospective-discovery-trial) over 20 US trading sessions at 18:00 New York. Freeze calendar, roster, sources, code, model, prompts, time and budget. | Audit every eligible mechanism, including omissions. Require [approval quality](#approval-quality) and the common gates below. A pass earns one further industry trial. |
| C · Broader | Repeat in grid and energy. Run a fresh 20-session no-hint period with an unseen industry. | Require B gates, no regression on the frozen case set, and one supported theme with an indirect beneficiary in the holdout. No eligible theme is inconclusive. |
| D · P1 | Run [five matched comparisons](discovery-pilot.md#p1-comparisons) one at a time on frozen P0 with untouched cases. | Retain only passing additions. Never change a running B or C comparison. |
| E · Telegram | Verify primary coverage, 20 baseline trading days, four weeks of paired rankings, seven consecutive reviewed delivery previews and independent miss review. Keep legacy and new studies separate. | Require C success, selected D features passing, named owner opt-in, budget and permissions, exact replies and zero unresolved critical misses, unsupported citations, privacy issues or ambiguous sends. |

**Common gates.** Limit daily briefs to two slots total. Review the independent
inventory of events, eligible mechanisms, earliest qualification times and
first correct approvals. Measure delay from eligibility to approval and to the
first supported brief. Keep prior exposure and unreviewed cases visible.
Weekly repeats earn no additional discovery credit.

- Distinct useful divided by displayed slots ≥60%. Repeats divided by slots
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
  answer and cost per useful discovery. Internal B/C and P1 comparisons share
  the remaining allowance. No billable fallback when exhausted.

For C, count one theme per commercial mechanism independently of issuer credits.
Measure verified surfaced themes divided by all surfaced themes and by the independent
eligible census. Record event → proposal → approval → brief → useful counts, omissions,
manual seeds, missed reversals and lead by industry.

For release D, freeze P0 event grouping. Compare top-five lexical, hybrid and
reranked passage completeness at equal
tokens, including a late passage, paraphrase, negation and $350m/$710m denominator.
Require reproducible peer labels, including the four-vs-nine analyst and ten-vs-six
report conflict with no combined label. Compare selection explanations on the same cases and ranking.
Check repeat questions against the previous internal reader and report median active time and tokens
with 50% and 40% savings as aspirations. Test summary grouping separately from
individual approval pings. A gain in speed never excuses lost evidence.

**Later outcomes.** Follow the [market replay and Telegram plan](discovery-monitoring.md).
Freeze the basket at first eligible approval. Keep each later price, business
confirmation and change in status outside the original decision. Verify
upside and downside, overlapping cohorts, missing prices, calendar gaps,
withdrawals and quiet weeks. Test the monthly section at a year boundary.

**Required artifact at each gate.** Save an immutable manifest with code and data
hashes, expected cutoffs, versions and cost policy. Produce a side-by-side table,
detection lag, approval funnel, misses, reversal example, latency, cost per useful
idea and advance/revise/stop decision. Store private review keys separately.
For a failed experiment log hypothesis, change, matched control, denominator, outcome,
confounders, rollback and next untouched period. No gate changes live policy itself.
