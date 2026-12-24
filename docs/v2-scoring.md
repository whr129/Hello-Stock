# Research scoring and publication

[Architecture](../reports/hello-stock-architecture.html#ranking) · [Replay](v2-replay.md)

## Eligibility

Run `python -m news_agent.v2.sources` for a preview. Add `--apply` to opt the three
official feeds into research and private discovery. This command preserves alert policy.
It does not start model calls.

| Feed | Eligible publication |
| --- | --- |
| Federal Reserve monetary policy | Official policy statement |
| BLS CPI | CPI release |
| BLS Employment Situation | Employment release |

Collection covers a broader set than paid research. SEC feeds have been removed from
the default pack and disabled on the VPS. The three remaining feeds cover macro events.
[Free company source checks](v2-data.md#company-source-checks) run outside
the approved list. A reviewed issuer source is still required for company coverage. A missing company
feed prevents a full industry ranking. Never infer company evidence from a macro event.

Require an enabled global source, approved feed and release URL, usable title and
excerpt, and publication and observation times at or before the cutoff. Recovered
timestamps and historical imports cannot qualify. In mixed events, direct ownership
is checked against each individual observation.

## Budget and scoring

The scheduler checks up to 20 outstanding revisions every 15 minutes. Keep
`RESEARCH_DECISIONS_ENABLED=false` and `RESEARCH_MONTHLY_BUDGET_USD=0` until
the inputs pass review. Research and alert budgets are independent. The alert
policy has its own `MARKET_ALERT_STRICT_SOURCES` switch.

Each request carries at most three qualifying excerpts of 2,000 characters each.
Reserve the greater of the estimated cost and `RESEARCH_REQUEST_RESERVE_USD`
before network access. Cache by event revision, input digest, provider, model and
prompt version. Leave uncertain reservations in place pending verified cost,
request ID and operator reconciliation. Do not automatically retry ambiguous calls.

| Level | Rule |
| --- | --- |
| Event | Expected materiality = P(1) + 2P(2) + 3P(3). Missing scores stay null. |
| Issuer | Maximum active direct score, then independent sources and recency |
| Industry | Checked issuers at or above 2 divided by all checked issuers. Require complete coverage and at least five issuers. |

## Publication

A repeatable-read transaction freezes the evidence, eligibility, assessment time,
cost estimate and roster version. A scheduled snapshot uses a rolling 24-hour
window. An explicit previous run sets the window start to that cutoff instead.
Daily message comparison uses the last confirmed compatible delivery. Report stale
sources after two hours. A revoked observation withholds the affected snapshot.

The [bounded synthetic evaluation](../src/news_agent/evaluation/materiality.py)
uses the production request shape. Run `python -m news_agent.evaluation.materiality`
offline. `--live` contacts OpenAI with at most 24 synthetic cases and a $0.10
reservation ceiling. Alert labels are only a proxy for ranking quality.

[Live test results and budget recommendation](../reports/eval/v2-decisions-20261224.md)
