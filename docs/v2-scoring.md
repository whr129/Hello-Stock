# Archived research scoring and publication

[Architecture](../reports/hello-stock-architecture.html#ranking) · [Replay](v2-replay.md)

This page documents the retained V2 scoring and snapshot format for historical
reads and isolated replay. Scheduled scoring and snapshot publication are retired.
Current research uses [MCP report skills](discovery-interfaces.md) and the
[discovery ranking contract](discovery-mcp.md#deterministic-ranking-contract).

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
the default pack and disabled on the VPS. The three feeds above cover macro events.
[Direct issuer collection](v2-data.md#direct-issuer-collection) has a separate
opt-in. Requests for issuer releases require an exact ownership match, evidence
no older than 72 hours and a title that passes the promotional and calendar filters.
Broad news discovery and macro releases cannot establish company coverage.

Require an enabled global source, approved feed and release URL, usable title and
excerpt, and publication and observation times at or before the cutoff. Recovered
timestamps and historical imports cannot qualify. In mixed events, direct ownership
is checked against each individual observation.

## Budget and scoring

The retained scorer can process a bounded batch of up to 20 revisions in isolated
evaluation. It has no scheduled production worker. Keep
`RESEARCH_DECISIONS_ENABLED=false` and `RESEARCH_MONTHLY_BUDGET_USD=0` until
the inputs pass review. Research and alert budgets are independent. The alert
policy has its own `MARKET_ALERT_STRICT_SOURCES` switch.

Each request carries at most three qualifying excerpts of 2,000 characters each.
Reserve the greater of the estimated cost and `RESEARCH_REQUEST_RESERVE_USD`
before network access. Cache by event revision, input digest, provider, model and
prompt version. For additional reporting on the same event, an identical eligible
request can reuse a completed assessment. The new revision records the original
assessment ID and zero additional cost. A pending or uncertain request with those
same inputs blocks a second call. Leave uncertain reservations in place pending verified cost,
request ID and operator reconciliation. Do not automatically retry ambiguous calls.

| Level | Rule |
| --- | --- |
| Event | Expected materiality = P(1) + 2P(2) + 3P(3). Missing scores stay null. |
| Issuer | Maximum eligible direct score, then independent qualifying origins for the issuer and recency |
| Industry | Checked issuers at or above 2 divided by all checked issuers. Require complete coverage and at least five issuers. |

## Publication

A repeatable-read transaction freezes the evidence, eligibility, assessment time,
cost estimate and roster version. Archived scheduled snapshots used a rolling 24-hour
window. An explicit previous run sets the window start to that cutoff instead.
Daily message comparison uses the last confirmed compatible delivery. Report stale
sources after two hours. A revoked observation withholds the affected snapshot.

Snapshot version `materiality-v3.1` builds the same bounded evidence payload for
assessment and publication. Match the input digest, provider, model, prompt and
revision at the cutoff. An earlier assessment loses its place if its inputs no
longer qualify. Each issuer can use only its own qualifying sources for ordering.
After eligibility checks, identical copies for the same issuer set occupy one
of the three evidence slots. Each issuer counts the report once. Snapshots keep
every permitted citation, putting distinct reports before copies. A second copy
of the same report appears as a reprint in Telegram. The first delivery under
this version establishes a new comparison baseline.
With no model scores, qualifying releases lead by independent origin count and
recency. Unqualified mentions stay visible as unscored fallbacks. Event and
issuer IDs break remaining ties.
The probability formula, prompts, thresholds, and budget settings are unchanged.

Archived V2 coverage counts only issuer feeds with a clean poll
after activation and within the last two hours. A feed covers its own issuer.
The snapshot records the matched count and flags partial coverage. An unassessed
active event leaves the issuer unchecked. Earlier snapshots keep their version.

The [bounded synthetic evaluation](../src/news_agent/evaluation/materiality.py)
uses the production request shape. Run `python -m news_agent.evaluation.materiality`
offline. `--live` contacts OpenAI with at most 24 synthetic cases and a $0.10
reservation ceiling. Alert labels are only a proxy for ranking quality.

[Live test results and budget recommendation](../reports/eval/v2-decisions-20261224.md)

[Selection stress test and archived ranking diagnostic](../reports/eval/selection-20261225.md)
