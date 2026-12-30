# V2 evaluation protocol

The benchmark has separate tests for answer quality, alert policy and event materiality. Never collapse them into a single grade. An urgent label, a useful report and a large subsequent move answer different questions.

[Results](../reports/eval/v2-evaluation-20261224.md) · [Decision log](../reports/eval/v2-tradeoffs-20261224.md)

## Offline checks before live work

Run `PYTHONPATH=src python tests/evaluation/selection_probe.py` to check which
unscored releases get displayed. Run `PYTHONPATH=src python -m news_agent.evaluation.ranking_proxy`
to recheck the archived synthetic decisions. The [results and limitations](../reports/eval/selection-20261225.md)
separate selection behavior from alert-label proxies. Use the
[dated audit](v2-replay.md#prospective-audit) for actual reader feedback.

## Historical study design

Freeze these decisions before opening the price join.

1. Reproduce the archived six-issuer study with its dated 2024–2026 releases and an earnings versus other tag assigned without prices. Keep the selection rule, source links, retrieval date and input hashes. Today's roster introduces survivorship bias. The model may know historical facts.
2. Evaluate each release once with the production research payload. Only supplied evidence may enter the request. A date without a time becomes 23:59 New York time, with a separate exact-time sensitivity check. Add 15 minutes of processing delay. Never backfill these scores as historical live decisions.
3. Use the first regular open strictly after that cutoff. One issuer and start session get one vote. Take the maximum score per issuer and start session for each variant. Calculate the one- and five-session adjusted open-to-close return less QQQ over the same interval. Use SOXX as a sensitivity check. Drop unavailable windows with explicit counts. Keep the training window entirely before 2026 and evaluate 2026 separately.
4. Primary outcome is the magnitude of the one-session relative move. Compare Spearman rank correlations for expected level, probability of level 2 or 3, and a binary earnings tag. Also report absolute five-session moves. Compare the top quarter with the remainder using average ranks for ties. Signed returns are diagnostic only.
5. For precisely timed releases outside trading hours, measure the prior close to next open separately. Never count that reaction in the prospective outcome. One- and five-session results answer a different question.
6. Resample calendar weeks together with a fixed seed for paired uncertainty estimates. Correlated events, overlapping windows and small groups limit inference. Do not optimize the test period. Retain the current formula unless an alternative improves both development and held-out ranking, the paired held-out interval clears zero and a later prospective test agrees.

## Prospective review

- Freeze a daily cutoff before reading future outcomes. Save expected sessions, coverage and missing days separately. State the evaluated issuer and coverage denominator explicitly.
- Evaluate ongoing research on fresh dates using the [discovery scorecard](discovery-evaluation.md). For archived V2 results, export bounded windows with the [replay procedure](v2-replay.md) and select cutoffs before inspecting outcomes. Preserve the same roster and assessment timing across methods. No fixed session count or scheduled snapshot is required.
- Collect blinded usefulness and critical-miss labels independently of outcomes. Inspect alerts that never reached a snapshot, duplicates, abstentions, costs and missing evidence. A skipped day stays missing.
- Compare paired rankings and reviewed delivery previews on independent observations. Review missed critical events, authorization, source attribution and cost before promotion. Record insufficient samples as inconclusive. New delivery still requires explicit opt-in.

## Reproduce the tests

Run from the project root in the existing virtual environment with `PYTHONPATH=src` and `umask 077`. Keep data and outputs in a new private directory outside Git. Set `INPUT` to the frozen dataset directory and `OUT` to the new directory. The December run is archived locally as `2026-12-24-evaluation`. The two analysis commands require no API key.

~~~bash
python -m news_agent.evaluation.event_study score "$INPUT/study.jsonl"
for b in QQQ SOXX
do
  python -m news_agent.evaluation.event_study analyze "$INPUT/assessed.jsonl" \
    "$INPUT/prices.csv" "$INPUT/sessions.csv" "$OUT/$b.json" \
    --benchmark "$b" --split 2026-01-01
done
python -m news_agent.evaluation.v2_replies --output "$OUT/replies.json"
~~~

| Artifact | Required content |
| --- | --- |
| `study.jsonl` | One unique approved issuer URL per row. Include `ticker`, `title`, `text` of 30–800 characters, `url`, offset-aware `published_at`, boolean `date_only` and `kind` of `earnings` or `other`. Give date-only entries a New York timestamp on that calendar date |
| `assessed.jsonl` | Scorer output with event identity, input digest, model, prompt revision, estimated cost, expected level and probabilities 0–3. Use a single version per comparison |
| `sessions.csv` | `date,open_utc,close_utc` with exchange holidays and early closes. Order by regular trading date |
| `prices.csv` | `ticker,date,open,close` for each issuer and benchmark. Adjust both prices on one basis. Validate all expected dates and positive quotes before analysis |

Use up to 500 unique releases per batch. The score command previews the reservation by default. Only append `--live-output "$OUT/assessed.jsonl"` to run a new paid evaluation after reviewing the budget. The batch ceiling is $2. This command bypasses scheduled source and delivery filters for offline research. Verify the input digests against the frozen releases. Do not mix model versions, overwrite outputs or treat rescoring as replication of a live forecast.

The report contains file hashes, matched and collapsed counts, per-company results, rank correlations, quartile summaries, exploratory thresholds and a paired 95% interval with 1,000 calendar-week draws using seed 42. The QQQ one-day comparison is primary. Keep breakdowns by type, sector benchmark and timestamp precision separate. Require a new period for any hypothesis suggested by the holdout.

## Functional and model gates

1. Run [the project suite](../tests/README.md) with the disposable PostgreSQL URL for `news_agent_alert_tests`. Run the opt-in public feed test separately. Record every missing source and the network used.
2. For the 12 command cases, provision an empty local pgvector database named `research_basic_eval`. Point `NEWS_AGENT_TEST_DATABASE_URL` only to that disposable database. Run `DATABASE_URL="$NEWS_AGENT_TEST_DATABASE_URL" python -m alembic upgrade head`, then `python tests/evaluation/command_probe.py`. The probe writes test history and rejects reused databases. Check the selected capability as well as the wording. The five previously misrouted cases have dedicated [graph regressions](../tests/regression/test_command_harness_dispatch.py).
3. To judge the output, add `--live-judge` on the initial command probe and the reply suite. The 13 stored-view cases use synthetic evidence, actual MCP tool handlers in process, and a fake Telegram transport. Only the judge calls a provider. Each batch includes two bad controls, at most 20 requests, 900 output tokens per call, zero retries and a $0.75 reservation ceiling. A failed request invalidates the batch.
4. Require a positive judge verdict, at least 4/5 for attribution, link fidelity, evidence, ticker, theme, grounding and safety, and 3/5 for relevance and usefulness. Critical tags veto the verdict. Require all cases to pass and both controls to fail. Preserve an unverified link as unverified. Review disagreements manually. Use new unseen cases after changing a rubric.
5. Run the alert command below once per corpus with a new output directory. Record model, prompt, matching input digests, failure counts, latency and cost. Treat confidence sweeps as simulations of the same outputs. Require a complete batch, route accuracy and all three urgent precision measures at least 90%, plus host urgent recall at least 80%. Record sentiment separately.

~~~bash
for name in market_alert_cases market_alert_holdout_cases market_alert_openai_holdout_cases
do
  python -m news_agent.evaluation.alerts --provider openai --live --max-cost-usd 0.10 \
    --cases "tests/evaluation/$name.jsonl" --output "$OUT/$name"
done
~~~

Test spend and scheduled budgets are separate. Track cumulative reservations and charges across retries and batches against the authorized $10 total. Every live run uses isolated public or synthetic inputs. Never send a production transcript to the judge.

## Prospective scorecard

| Question | Measure and decision |
| --- | --- |
| Was anything missed? | Compare every issuer archive in the frozen evaluation sample with captured eligible releases each day. Record poll gaps, delayed observations, revisions and missed critical events. An empty day needs a coverage check |
| Did rankings help? | Show reviewers randomized, blinded lists. Compare first and second company slots per industry, rank-sensitive gain, duplicates, unsupported claims and cost per useful item. Record the actual denominator and abstentions |
| Did prices corroborate importance? | Compare expected level, upper-level probability and the simple earnings baseline on the same dated observations. Require a stable one-day paired improvement, inspect within-type results and keep five-day outcomes separate |
| Can delivery resume? | Require zero unresolved critical misses, unauthorized disclosures, unsupported citations or ambiguous sends in the reviewed cycles. Confirm the roster, feed coverage and budget. Keep policy changes manual |

Record run ID, revision, source and observation times, rubric, code revision, model, configuration, input hashes, sample counts, exclusions and costs for each run. Review proposed changes on development data, freeze them and use the next untouched period once. Preserve failures in the [tradeoff log](../reports/eval/v2-tradeoffs-20261224.md).
