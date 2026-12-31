# Hello Stock evaluation framework

[Run the scorer](../tests/evaluation/discovery/README.md) · [Engineering checks](discovery-verification.md) · [Migration](discovery-migration.md)

**Success means finding independently supported trends promptly, explaining
the business change and surfacing useful companies.** Score correctness,
detection lag and subsequent business and price outcomes separately. Use
the accepted internal version for regressions. A composite score could hide
one unsafe approval behind hundreds of routine successes.

[Historical price check and recurring reports](discovery-monitoring.md)

## What we can measure today

| Evidence from the local run | Result | What it establishes |
| --- | --- | --- |
| Existing V2 MCP and harness tests | 18 passed | The existing reader and adapter pass their tested contracts. |
| [V2 reply harness](../src/news_agent/evaluation/v2_replies.py) | 13/13 passed | Real V2 handlers against synthetic evidence and mocked transport. No live judge. |
| [Story holdout](../scripts/benchmark_story_dedupe.py) | 9 duplicate and 11 distinct pairs | Same-publisher rewrite checks found 3/9 with 0 false merges. Guarded MiniLM found 4/9 with 3 false merges. This small test cannot validate the proposed hybrid deduplication. |
| [Discovery scorer](../src/news_agent/evaluation/discovery/) | 31 synthetic cases across five sections | Planted failures are detected. The inputs are scripted recordings. These numbers measure the evaluator's behavior. |
| [Market replay](discovery-monitoring.md#historical-price-check) | 3 historical proxy baskets, 7 mature windows | Price calculations only. Production had 10 private candidates and zero approved themes at review. |
| [Hybrid ranking integration](../tests/regression/test_discovery_ranking_c_postgres.py) | Fictional PostgreSQL evidence and mock provider | Verifies daily reordering, weekly support, abstention, exact replies, rights, budget and withdrawal handling. No model quality estimate. |
| [Real B/B2/C headline comparison](../reports/eval/discovery-attribution-20261230.md) | Historical replay completed | Lead usefulness improved with attribution filtering. Fresh dates and verified-theme quality remain unmeasured. Keep B as the default. |
| [Article-opening priority](../reports/eval/headline-importance-live-20261231.md) | 518 paired headlines, 512 live Decisions calls, 84 fictional controls | Useful picks rose from 160 to 173 under selective review. The archive measures reading priority. Full-article evidence yield remains unmeasured. |
| [Decisions false negatives](../reports/eval/headline-importance-prompts-20261231.md) | Same 518 cases, three new live predicates, separate financial-results rule | Recovered 31 of 43 model misses and lost three earlier hits. Selected 201 useful headlines in 127 estimated incident groups. Five routed requests had unusable scores. |
| [Fresh headline validation](../reports/eval/headline-importance-fresh-20261231.md) | 311 unseen headlines, 280 dated in the window, five diagnostic replays | V3 gained seven useful headlines but covered 34/67 stories versus 35/67 for V1. All five replays returned refusals. Hold deployment and address skipped and repeated coverage. |
| [Ten-day shortlist comparison](../reports/eval/headline-importance-multiday-20261231.md) | 1,118 headlines, 1,042 live Decisions calls, three untouched validation dates | Final holdout coverage rose from 25/105 to 58/105 useful stories. Precision fell from 96.8% to 88.1%. This comparison used a keyword shortlist. |
| [All deduplicated leads and event extraction](../reports/eval/article-events-20261231.md) | Ten-day replay and 48 live calls on 24 UK regulator releases | Decisions plus fallback covered 224/275 useful stories. Five paragraphs plus local citation matching supported 4/8 fresh cases. Keep article extraction experimental. |
| [Publisher access, attribution and grounding](../reports/eval/publisher-grounding-20261231.md) | 368 publisher hosts, 963 live headline calls and 274 live extraction calls | 216 pages passed the text and date screen. Seven fewer incidental links. Only 2/10 supported events on the final unseen releases. Keep automated extraction off. |
| [Selective article reader](../reports/eval/selected-articles-20261231.md) | 64 archived releases, three live page checks, local rules only | 14/15 candidates matched exactly. The rules abstained on 49/64 releases. Keep private pending fresh publisher testing. |
| [Company event pipeline](../reports/eval/reading-pipeline-20261231.md) | 58 live headline scores, 13 publisher probes, 40 issuer releases and 48 newly sampled licensed articles | 5/16 exact positive cases versus 0/16 before. Both missed all six holdout positives. No production activation. |

## How a run works

```mermaid
flowchart LR
    A[Permitted sources at cutoff] --> B[Freeze revisions and versions]
    B --> C[Independent archive review]
    B --> D[Run baseline and challenger]
    D --> E[Record events, decisions, calls and answers]
    C --> F[Blind labels and adjudication]
    E --> F
    F --> G[Offline scoring and paired differences]
    G --> H{Safety and evidence complete?}
    H -->|No| I[Block or collect missing evidence]
    H -->|Yes| J[Owner usefulness review]
    J --> K[Release review]
    J --> L[Later market outcomes]
```

| Dataset | Used for | Separation rule |
| --- | --- | --- |
| Synthetic controls in Git | Every change, including intentionally wrong outputs | Validate accounting and policy failures. Never claim real precision from fixtures. |
| Historical development | Explore extraction, deduplication, voting thresholds, prompts and rank parameters | Group reprints, amendments, issuers and related mechanisms before splitting. Record every experiment. |
| Untouched historical holdout | Compare frozen alternatives once | Use later dates and unseen mechanisms. Hold back one entire industry. No tuning after seeing labels. |
| Ongoing production review | Find what was actionable and new to the owner | Review collected periods, including quiet and failed intervals. Keep corrections, private notes and delivery receipts separate. No fixed calendar or separate company cohort. |

A **case** has an evidence cutoff, committed read boundary, source rights,
roster, expected inputs, versioned policies and one or more permitted answers.
Use first usable observation time. Never move a later import, correction or
vote into an earlier decision. Hide labels and future outcomes from both arms.
Lock the evidence and comparison rules first. Seal owner judgments after blind
review and before scoring. A missing label is unknown. It cannot become a
negative. Report every excluded case and denominator.

## Component scorecard

Existing product gates still apply. **New numerical targets below are proposed
starting points** to freeze before the first real comparison. Tighten them on
development evidence only. A hard safety violation blocks the affected path.

| Component | Comparison and measure | Success or action |
| --- | --- | --- |
| Sources and headline screening | Reconcile expected releases against issuer archives. Sample rejected headlines too. Measure capture recall, delay p50/p95, wrong issuer, outages and fetches per verified event. | No missed critical correction or wrong issuer. Proposed ≥95% recall for independently verifiable releases. Unknown archives leave a coverage gap. |
| Extraction and event updates | Rules vs optional model on identical passages. Score cited field precision and recall by amount, unit, period, party, direction and negation. | Proposed ≥95% field precision, no critical unit, identity or cancellation errors. Keep paid extraction only if omissions fall within budget. |
| Deduplication | Compare existing rules, text, vectors and hybrid D. Measure candidate recall at K separately from final pair precision and recall. | Fewer missed copies than text alone without lower merge precision. Zero distinct-order merges, lost corrections or false issuer votes. [Full protocol](discovery-verification.md#p0-deduplication-benchmark) |
| Decisions | Freeze eligible packets. Compare proposed thresholds with adjacent settings. Track validity, refusals, false approvals, reliability by probability band, Brier score and cost per correct decision. | Reject failed, ungrounded or ineligible votes. No spend on copies. An outage holds new approvals. |
| Theme discovery | Unknown-mechanism census, independent evidence, approval precision, recall, delay and suspension recovery | [Theme benchmark](#theme-discovery). Zero bypasses and missed reversals. |
| Company and industry links | Blindly verify each hop, company role, dated industry and disclosed vs inferred status. Include a theme with no beneficiary. | Zero invented contracts or unsupported published beneficiaries. Report direct and indirect link recall separately. |
| Hybrid passage search | Exact and text retrieval vs hybrid on frozen events. Check top-five passage recall, citations, challenging evidence and token cost. | Better coverage at equal cost or equal coverage with fewer tokens. No lost critical qualifier. Exact lookup stays deterministic. |
| Industry and theme metrics | Recompute denominators from dated memberships. Replay a feed outage, zero prior count, enrollment, declining orders and mixed evidence. | Exact agreement with hand calculations. Missing data stays unknown. Enrollment alone never creates momentum. |
| Ranking and brief | Same shortlist, same evidence, same corrections, two daily slots or five weekly | [Paired B/C test](#ranking-b-versus-c). Decide separately for daily and weekly. |
| MCP and agent | Real restricted reader, recorded calls, blinded answers and fake Telegram | [Contract and skill tests](#mcp-tools-and-agent-skills). No disclosure, stale answer or unintended side effect. |
| Delivery and alerts | Rehearse approval bursts, duplicate sends, receipt loss, owner veto, explicit restore and UTC offsets. Compare matched alert load. | One eligible intent per new theme, no blind retries, no missing correction, no unauthorized send and ≤10% alert p95 regression. |
| Storage and migration | Empty and populated upgrade, repeated backfill, old replies and zero projection grants. Measure query p95, bytes per event, locks and memory. | Reconcile all revisions, never send history, keep scoring independent of snapshot retirement. Apply [VPS limits](discovery-migration.md#monitoring-and-stop-conditions). |

## Theme discovery

The unit is a **distinct business mechanism at a cutoff**. Ten articles about
one contract still represent one commitment. A catchy title earns no credit.
Adapt [NIST Topic Detection and Tracking](https://www.nist.gov/publications/topic-detection-and-tracking-evaluation-overview)
to separate finding a new development, linking evidence and being first.

1. **Build an independent inventory.** Review permitted issuer archives before
   seeing system suggestions. Record the affected product, business change,
   direction, period, aliases, opposing facts, exact passages and the earliest
   instant each criterion became true. Include mechanisms missed by every arm.
2. **Run without hints.** Compare current V2 title pairs, local grouping and
   LLM proposals on the same event stream. Give each the same eligibility and
   Decisions policy. Repeat on clean labelled events to isolate upstream losses.
3. **Match blind.** Review a shuffled union of the inventory and predictions.
   Match by mechanism, direction, period and event support. Resolve disagreements
   before unblinding. Assign a stable mechanism ID. A new valid discovery absent
   from the first inventory enters the shared census for every arm. Record
   unmatched predictions as false positives only after review. A broad proposal
   cannot claim multiple themes. A duplicate only earns credit once.
4. **Check authorization independently.** Require three different issuers matched
   to three distinct commercial events in 30 days, dated permitted primary
   disclosures, no unresolved material contradiction and a validated high-confidence
   vote. Check a shared order, a parent and subsidiary, a late third source,
   a refusal, withdrawal and Revert. Require explicit Restore after a lock.
5. **Count first appearances once.** Keep lifecycle replay separate from
   independent quality samples. Report proposals → eligible → approved →
   surfaced → useful, split by industry and support density. For every miss,
   record the first stage that failed.

| Measure | Denominator | Decision |
| --- | --- | --- |
| Proposal recall | All independently labelled plausible mechanisms, even if still private | Prefer higher recall than local grouping at matched budget. Report duplicates and precision too. |
| Approval precision | All new approvals, including duplicates and invalid approvals | ≥95% over ≥30 positive automatic decisions with ≥30 distinct negative controls. Show the 95% Wilson interval. |
| Approval recall | All independently eligible mechanisms, including never proposed | No regression against the strongest safe baseline. A silent system cannot pass on precision alone. |
| Delay | Correct approval time minus earliest complete eligibility | Report median and p95, with misses separate. Proposed target is a decision by the next eligible proposal batch. |
| Correction safety | Every required withdrawal or reversal, including cases outside the ranking | 100% suppression of invalid claims on the next read. No vote, owner or independence bypass. |

Thirty correct approvals out of thirty still give a Wilson lower bound near
89%. The 95% precision target is an operating threshold. Evidence may remain
inconclusive with sparse observations. Keep preview mode and gather independent
observations. Do not loosen the three-issuer rule.

## Ranking B versus C

The [initial comparison](../reports/eval/discovery-pool-20261230.md),
[B2 and headline experiment](../reports/eval/discovery-pool-b2-20261230.md)
and [company attribution replay](../reports/eval/discovery-attribution-20261230.md)
measure which observed links merit investigation. Keep their blinded lead
labels separate from verified research, owner judgments and promotion gates.
For attribution changes, freeze the inputs and reuse usefulness labels on
unchanged headline and ticker pairs. Separately review the combined shortlists
for direct, incidental and unclear company roles. Count rejected model choices
as fallbacks and report their contribution to the delivered result.

**B** computes the deterministic order. **C** can select, reorder or abstain
from B's ten eligible candidates. First freeze corrections, private repeat
suppression, permitted evidence, dates and opportunities. Then hide which
method produced each answer. Use the [ranking definitions](discovery-mcp.md#deterministic-ranking-contract)
and the same binary usefulness rubric for both methods.

| Question | Measure |
| --- | --- |
| Did the shortlist contain the useful ideas? | Recall@10 = useful items retrieved / all useful items in the independently reviewed eligible universe. A miss here limits both arms. |
| Did the best daily choices appear first? | nDCG@2 uses weights 1 and 1/log₂(3) for the first and second slots. Divide useful gain by the ideal gain from the full eligible census. No useful item means undefined ranking quality. |
| Did a weekly review use its space well? | Useful themes / 5 on eligible weeks. Also report useful items / displayed items so unfilled slots and poor choices remain distinguishable. |
| Did C help reliably? | Compare model-only C with its matched B on the same days. Report all C attempts including fallback and failure separately. Track unavailable results, useful counts, correction recall, repeats, extra cost and latency. |

Use [judged ranking metrics](https://www.elastic.co/docs/reference/elasticsearch/rest-apis/search-rank-eval)
with **Useful** only for verified, previously unknown changes worth a specific
follow-up. Repeated, known or irrelevant cases earn zero. Owners judge utility.
Label the full census or declare retrieval recall unmeasured. Neither an
LLM judge nor later returns may fill missing owner ratings.

**Proposed promotion rule per skill**

- Collect at least 20 informative daily pairs or 10 weekly pairs and at least
  10 independent blocks for the corresponding skill. Use non-overlapping time
  blocks and group correlated mechanisms together. Average paired deltas within
  a block, then equally across blocks. Use 2,000 seeded block bootstrap resamples.
  With limited blocks the interval is exploratory. Extend collection if uncertain.
- Require ≥0.05 absolute gain in daily nDCG@2 or weekly useful share@5, with
  the 95% interval entirely above zero. The delivered mix must preserve useful
  count, grounding and corrections without more critical misses or repeats.
  Require no invalid selections, cost within budget and latency within the
  predeclared service target. A tie, missing comparison or failed gate retains B.
- Count identical fallback as B. Never report it as C success. An invalid
  pre-validation attempt belongs in the failure log even if B saved delivery.
  Audit correction recall separately. A top-ten list cannot hide a withdrawal.

Product coverage and ranking improvement are separate measurements. Keep B
when the paired comparison is inconclusive. No fixed observation period blocks
collection or evidence-backed research.

## MCP tools and agent skills

Use [MCP conformance](https://github.com/modelcontextprotocol/conformance)
for wire compatibility against the pinned SDK and protocol. Separately run
these product tests against disposable PostgreSQL, a restricted role and
the real registered handlers. Repeat with zero legacy runs and unrelated
populated runs. A correct refusal is a successful result.

| Tool | Critical check |
| --- | --- |
| `rank_research` | Stable order and tie-breaks, denominator, unknowns, rank eleven after ten private repeats |
| `get_events` | Distinct same-day orders, correct event fields, revisions, units, withdrawal |
| `get_themes` | Approved mechanisms only, correct comparison windows, no suspended positive result |
| `get_companies` | Dated ticker, verified exposure, no inferred contract presented as disclosed |
| `search_evidence` | Exact version or gap, permission revoked between pages, no replacement citation |
| `get_timeline` | Two quarters, original rationale, later correction, no future observations |
| `get_changes` | Explicit baseline, missing history, closed claims and corrections independently of rank |

Require **100% of deterministic tool cases**, no unauthorized results,
side effects or paid calls, and local p95 under two seconds on the agreed
20-item load. Check malformed input, cursor tampering, changed pins, denial,
transport outage and permission changes. A denied query cannot fall back
to a more privileged reader.

For each [skill](discovery-interfaces.md#skill-catalog), start with a user
request or scheduled trigger. Capture allowed arguments, returned references,
pins, status, cost, time and final claims. Accept equivalent predeclared paths.
Score skill choice, task outcome, required corrections and claim-to-citation
support independently. Check the actual outbox and database for side effects.
This follows [OpenAI's skill evaluation pattern](https://developers.openai.com/blog/eval-skills).
For answer grounding, borrow the evidence-linked question format from
[FinanceBench](https://arxiv.org/abs/2311.11944). Use our own dated disclosures
and permissions for production decisions.

- **Proposed first real set** — At least five cases per tool and ten per skill.
  Include success, ambiguity, empty results, corrections, revoked evidence,
  unavailable models, injection and out-of-scope requests. Run high-risk agent
  tasks three times if the budget permits. Report the fraction passing all
  three runs, following [τ-bench](https://arxiv.org/abs/2406.12045). Never pick
  the best answer. Unrun repetitions remain unmeasured.
- **Deterministic checks first** — Require ≥90% successful agent tasks, all
  critical tasks correct, zero unsupported published claims and no more than
  five calls including retries. Verify authorized fallback, dates, cited
  revisions, correction visibility, quiet-day behavior and abstention.
- **Blinded judge second** — Give a separate judge the task, permitted reference
  passages and answer. Hide method, ranking and returns. Require explicit
  pass/fail findings on factual support, quantities, attribution, contradiction,
  uncertainty and usefulness of the next question. Reject a fabricated link,
  unsafe instruction, unit swap or unsupported relationship. Include corrupted
  controls and reverse answer positions in pairwise reviews.
- **Calibrate** — Double-score an initial 20 or more answers including at least
  ten corrupted controls. Require ≥90% agreement with human adjudication, zero
  accepted critical corruptions and ≥90% pass on real unmodified answers. Run
  controls in a separate pack. Report judge coverage and disagreements. A mixed
  or fallback judge run cannot clear the gate. Follow [OpenAI's evaluation guidance](https://developers.openai.com/api/docs/guides/evaluation-best-practices).

## Release and monitoring

| When | Action |
| --- | --- |
| Each change | Run offline controls, focused tests and the existing V2 suite. Turn confirmed regressions into sanitized cases. |
| Before a model, prompt or ranking change | Freeze one variable, run development comparisons, then one untouched holdout. Record gains, failures, uncertainty and rollback in the experiment log. |
| Before proactive delivery | Review source coverage, missed events, approved evidence and delivery previews. Verify exact replies, duplicate prevention, recovery and explicit opt-in. |
| Daily and weekly | Track source gaps, invalid citations, reversals, fallback, cost and latency daily. Review misses, duplicates and owner usefulness weekly. Revert an unsafe feature independently. |
| Later | Keep next-open to 30/90/180-day sector and broad-market comparisons separate from selection. Include losses, delistings and unavailable observations. No automatic retuning. |

**Product review** — Compare observed results with the independent event census
and the [scorecard](#scorecard). Review [approval quality](discovery-verification.md#approval-quality),
corrections and unresolved safety issues before enabling the affected capability.
Missing samples remain inconclusive. Review lag, confirmed milestones and
[mature returns](discovery-monitoring.md) separately. A score does not enable
a paid call or delivery by itself.

**Budget** — All live evaluation calls, generation, embeddings, retries and
judges share the remaining **$10 cumulative** allowance. No per-run reset.
A production release would share **$5 per UTC month** for the new work.
Keep zero-cost deterministic reads available. Unknown spend or missing
evidence means hold. [Ledger policy](discovery-data-design.md#spending-and-calibration)

## Ongoing product evaluation

Use the production roster and recorded source coverage. Freeze each comparison's
evidence cutoff, code, policy, model and labels before scoring. Evaluation samples
do not change collection membership or create a separate production group.
There is no fixed optical cohort, required session count or trial completion gate.

Replay the accepted version and each challenger on the same dated cases after
parser, deduplication, model, prompt and ranking changes. Include approvals, holds,
withdrawals, owner Revert, explicit Restore and corrected company links. Audit
missed events against an independently reviewed archive, including mechanisms
that neither version proposed. Report capture, eligibility, approval and first
cited report times separately. Later imports cannot earn earlier discovery credit.

For autonomous discovery, hold out dates and at least one industry from development.
Supply no sector, theme or ticker hints. Count each business mechanism once and
report proposal, eligibility, approval, usefulness and indirect beneficiary counts.
Sparse evidence remains inconclusive. Manual seeds earn no autonomous credit.

The owner labels first appearances Useful, Already knew or Irrelevant before
seeing later prices. Useful requires a verifiable development worth follow-up.
Silence is unrated. Reprints and renamed themes consume slots without fresh
discovery credit. Keep correction review independent of the selected shortlist.

## Scorecard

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
