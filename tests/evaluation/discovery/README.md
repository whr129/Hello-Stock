# Run the discovery benchmark

[Scorecard](../../../docs/discovery-evaluation.md) · [Scoring code](../../../src/news_agent/evaluation/discovery/) · [Trial](../../../docs/discovery-pilot.md)

From the repository root with development dependencies installed, run the
following commands. They need no database, models, credentials or internet.

```bash
PYTHONPATH=src .venv/bin/python -m news_agent.evaluation.discovery
PYTHONPATH=src .venv/bin/python -m news_agent.evaluation.discovery --json
PYTHONPATH=src .venv/bin/pytest -q tests/unit/test_discovery_*.py
```

The default pack contains **deliberate failures**. It tests whether the scorer
can detect them. The two ranking arms, tool calls, decisions, durations and
judge verdicts here are synthetic. No application or provider runs in the scorer.
A successful command means the inputs were scored. Read the section screens.
`Independent review required` is the strongest possible automated result.

For the source and extraction stages, [replay dated issuer releases](replay/README.md)
against a separately reviewed archive. That command runs the local extractor
and uses a different input format from the recordings below.

## Evaluate a new recording

1. Use one private folder under ignored `data/` for each system and split.
   Freeze the source manifest, cutoffs, rights, owner history, expected tasks,
   thresholds, code revision, model, skill and prompt versions in the trial log.
   Never feed labels to the system. Use pseudonymous IDs. Keep private texts,
   credentials and unredacted traces out of the pack.
2. Produce one or more `*.labels.jsonl` files and matching `*.observations.jsonl`
   files. Each record has a unique `id`, a `kind` and a `data` object. Match
   by ID and kind across files. Supported kinds are `themes`, `daily`, `weekly`,
   `mcp` and `agent`. One section can run alone. A missing observation, duplicate
   ID or changed label digest fails the run. Record real failures explicitly.
   Mark an incomplete archive or missing adjudication inconclusive outside the
   scorer. Never replace a missing run with an empty success.
3. Seal reviewed labels, then run the digest command below. Copy the digest into
   [manifest.json](manifest.json) in the new folder. Set `benchmark` to the frozen
   dataset version and `system` to the run or commit identifier. Choose
   `synthetic`, `development`, `holdout` or `prospective` for `split`.
   Freeze the manifest independently of predictions. A digest detects changes
   against that manifest. It cannot establish the provenance of a label.
4. Reuse the same sealed labels across arms. Keep demo and real rows separate.
   Store the resulting Markdown and JSON reports privately alongside the trial
   log. Compare only identical benchmark versions and label hashes.

```bash
PYTHONPATH=src .venv/bin/python -m news_agent.evaluation.discovery --pack data/trial --label-digest
PYTHONPATH=src .venv/bin/python -m news_agent.evaluation.discovery --pack data/trial
PYTHONPATH=src .venv/bin/python -m news_agent.evaluation.discovery --pack data/trial --json
```

## Recording contract

| Kind | Label | Observation |
| --- | --- | --- |
| [Themes](themes.labels.jsonl) | Independent cutoff census with `proposal_valid`, earliest `eligible_at` or null, verified issuer/event pairs and `available_at`. All times require offsets. Mark mandatory suspensions. | [Proposed IDs, approvals and suspensions](themes.observations.jsonl). Use blindly adjudicated mechanism IDs. Derive `decision_passed` from the validated vote log. |
| [Daily and weekly](ranking.labels.jsonl) | Independent `block_id`, complete eligible mapping of ID to blind usefulness, required corrections. Exclude previous repeats before ranking. | [One common ordered shortlist and both selections](ranking.observations.jsonl). Record C as `model`, `fallback` or `failure`. Use an empty model selection for a valid abstention. B must select the first two or five available cases. |
| [MCP and agent](traces.labels.jsonl) | Task, expected skill or null, allowable normalized tool paths, outcome, expected statements with acceptable citations, corrections and criticality. | [Actual ordered calls and answer](traces.observations.jsonl). Include violations, elapsed milliseconds, cost or null, and optional blinded judge and human verdicts. No rating means null. |

**Theme labels.** Give every independent test window its own census. Map
renamings to one mechanism. Preserve actual duplicates in predictions. Group
share classes and related issuers into independent parent IDs. Collapse reprints
and shared orders into one event ID before assigning support. A later suspension
is a new test of current validity. Do not count repeated snapshots of the same
mechanism as independent approvals for the real release gate.

**Ranking.** `b_*` covers all baseline rows, `c_*` the delivered mix, and
`c_model_*` genuine model attempts only. Invalid selections get zero useful
credit. Correct abstentions are separate. The paired difference includes only
model attempts with a valid B baseline and defined quality in both arms.
An interval needs ten independent blocks. Use the paired result for attribution,
then inspect delivery failures and costs separately.

**Traces.** Normalize opaque tokens consistently within a case, including
follow-up `args.read_pin`. Keep actual argument values, response status,
ordered result references with revisions and returned pin. Capture every retry
and any extra action. Extract **every** material statement into a reviewed
atomic claim ID. Bind it to actual citations, including an empty list for an
uncited claim. Split multi-source facts into separately required atoms. An
invented statement must retain its own unmatched ID. A permitted citation
must also occur in the recorded tool responses. Compute `violations` from the
test harness and state diff. The answering model must never grade itself.

## Limits and experiment log

The scorer consumes normalized observations. It cannot verify raw source
rights, run the future server, infer semantic equivalence, independently
authenticate model calls or know the owner's private novelty judgment.
Check those through the [test matrix](../../../docs/discovery-verification.md#mcp-and-agent-evaluation).
Use the [existing V2 probes](../../../docs/v2-benchmark.md#reproduce-the-tests)
for today's runtime. Live judging requires a separate budgeted run.

For each change record hypothesis, single changed parameter, frozen control,
split and hashes, eligibility and omissions, cost and latency by arm, primary
difference and interval, safety failures, reviewer, decision and next untouched
period. Preserve the original failure and regression test. Do not promote from
a synthetic pack, a single average or an unreviewed model judgment.

## Theme regression and price outcomes

To compare two builds, put their observations beside the **same** frozen
labels and corresponding manifests. Give each build a different system ID.
The comparison reports per-case regressions alongside absolute safety gates.

```bash
PYTHONPATH=src .venv/bin/python -m news_agent.evaluation.discovery \
  --pack data/candidate --against data/accepted
```

Use separate, private input files for the [market study](../../../docs/discovery-monitoring.md).
The first approval for each mechanism supplies a single JSON line with
`id`, timezone-aware `signal_at`, `direction` (`up`, `down`, `mixed`),
`members` (array of distinct dated company symbols) and `sector` (reference
symbol). Freeze business milestones and thesis versions in the audit log.
Use the [V2 adjusted price and session CSV formats](../../../docs/v2-benchmark.md#reproduce-the-tests).
Supply a full reference series across the exchange calendar. Missing benchmark
dates invalidate the input. Missing sector or member prices are reported by
horizon. Partition the panel for the existing file and row limits if necessary.

```bash
PYTHONPATH=src .venv/bin/python -m news_agent.evaluation.discovery.market \
  "$INPUT/signals.jsonl" "$INPUT/prices.csv" "$INPUT/sessions.csv" \
  --as-of "$CUTOFF_UTC" --benchmark "$MARKET"
```

Append `--telegram-preview` for local text. Optionally add
`--weekly-pack data/closed-week` with independently adjudicated theme cases
for the previous complete New York week. The pack's approval counts must use
first decisions, with no daily duplicates. A missing pack shows review pending.
No Telegram credentials, scheduled process, publication, model or network
request is involved. Prices are evaluation inputs only.

## Correction controls

The offline writer binds one unambiguous statement to one commitment. Split
multi-statement disclosures only with independently assigned commitment IDs.
Otherwise the checkpoint stays incomplete. A later reprint cites its original
revision. A reworded positive claim after withdrawal requires review, even on
retry. The [walkthrough](../../regression/test_discovery_walkthrough_postgres.py)
covers these cases. A partial preview can deliver authorized corrections only
and never moves the baseline. Revoking access to the evidence for a suspension
must keep the old approved version locked.

The security view changed during development of migration 0016. Recreate
disposable databases that ran its earlier draft before testing this revision.
