# What Codex Finance should be able to ask Hello Stock

[Product plan](opportunity-discovery.md) · [P0](discovery-p0.md) · [P1](discovery-p1.md) · [Current MCP contract](v2-mcp.md)

**Objective** — Move from a broad question to one verifiable research case
without asking the investor to assemble a history, supply a ticker or repeat
last quarter's research.

Hello Stock supplies dated public evidence, coverage, relationships and changes.
Codex Finance can check external information, estimate the financial impact,
compare competitors and challenge valuation assumptions. It must distinguish
new external analysis from the frozen record. A personal note, trade or web
search never becomes an approved company disclosure.

## P0 research tasks

These are proposed capability names for the product. The five tools already
available are listed below. Engineering can compose existing reads where they
answer the question fully. Each task needs a demonstrable answer and a way to
inspect its evidence. There is no requirement for seven additional endpoints.

### 1. `discover_emerging_themes`

**Ask** — “What business trends accelerated over the last 30 days, and what
weakened?” A date and scope are optional. Neither a ticker nor a theme is required.

**Return** — Up to five approved, published themes with the cutoff, population
checked, commercial milestones, changed issuer counts, contrary events and
first known dates. Explain the 7-day comparison and 30/90-day context where
available. Show a clear gap for a partial baseline. Distinguish zero qualifying
themes from no published data.

### 2. `find_beneficiaries`

**Ask** — “Who else benefits from that shift, beyond the obvious seller?”
Start with the selected theme and keep its cutoff. Optionally narrow by role.

**Return** — The direct seller and supported indirect candidates by role.
Trace each link from economic change to company exposure. Show disclosed facts,
inferences, financial scale, next milestone, contrary evidence and why the
candidate deserves review. Include an attention comparison only when supported.
A valid answer can contain a theme with no verified beneficiary.

### 3. `search_evidence`

**Ask** — “What did these companies say about production orders before May 10?”
Require a company or a specific topic. Accept a bounded time range and page size.

**Return** — The latest permitted revision known by the requested cutoff for
each distinct event, including corrections known by then. Supply dated
passages, publisher, original URL when present, revision reference, coverage
and continuation. Begin with verified issuer and macro releases under the
[planned search policy](v2-mcp.md#planned-evidence-search). An eligible
release may exist before a completed research run. Label that distinction.
Use the exact event lookup for a citation already shown to the investor.

### 4. `get_thesis_timeline`

**Ask** — “When did the case for this supplier start, and what changed each
quarter?” Start with a company and a theme or specific economic claim.

**Return** — Earliest retained support, initial rationale, dated milestones,
contradictions, unresolved tests and the current conclusion. Include a source
reference for each transition. Separate a missing period from a period with
no change. The first retained event cannot establish the first market-wide
occurrence. Return only the public evidence behind the case.

## P1 follow-up tasks

| Proposed capability | Investor request | Required answer |
| --- | --- | --- |
| `get_research_changes` | “What changed since this review?” with a permitted baseline reference and end cutoff | Prior and current facts, additions, reversals, unchanged assumptions and comparison gaps. Name both dates. A missing baseline never defaults to an empty change set. |
| `find_contradictions` | “What could invalidate this claim?” with a company or theme and claim | Exact conflicting passage, date, affected assumption, whether superseded and remaining uncertainty. Separate lack of evidence from evidence against the claim. |
| `get_attention_gap` | “Which of these companies has less analyst or media attention than its peers?” | As-of date, universe, measurement, peer count, median, exclusions, limitations and contrary signals. No estimated upside. |

The four P0 tasks plus `get_research_changes` form the core workflow. Contradictions and peer
comparisons can appear inside a brief or follow-up before they need dedicated
tools. P0 always includes known contrary evidence and risks. P1 adds the
targeted search and comparison.

## How existing reads contribute

| Available today | Reuse | Missing product behavior |
| --- | --- | --- |
| `get_themes` | Reviewed themes, growth gaps and inferred exposure | Explain commercial progression across horizons and distinguish weakening from stale data. |
| `get_market_changes` | Industry breadth, leaders and attributed events | Trace indirect beneficiaries across industries and compare two explicit review points. |
| `get_company_timeline` | Retained company milestones and corrections | Connect events to one investment hypothesis and test quarterly completeness. |
| `get_signal_history` | Frozen issuer or approved-theme snapshots | Explain a change in the underlying facts, including a change with no score. |
| `get_event_evidence` | Exact event and revision in a completed run | Answer new topic questions outside an already selected event using the proposed search. |

The current timeline examines at most 128 completed runs within 366 days.
A fast schedule can exhaust that limit quickly. A request for the last quarter
must state the period actually covered. A longer-term history is a P0 outcome.

## One complete research session

1. **Discover** — With no names supplied, May 9 has no approved theme. In the
   positive branch, May 10 adds C’s independent production milestone and a
   qualifying vote. Codex sees the same cutoff for results and follow-ups.
2. **Trace** — Module maker A shipped modules and supplier B reported orders.
   They participate in the same market. No direct contract is established.
3. **Verify** — Recover A's release, B's $12m order statement, the earlier
   $3m trial figure and C’s distinct disclosure. The evidence does not establish revenue growth.
4. **Challenge** — Ask whether cancellations, equipment reuse or customer
   concentration could undermine demand. Hand the remaining margin and
   valuation questions to Codex Finance.
5. **Return** — With May 10 as the baseline and May 12 as the new cutoff, B's
   withdrawal invalidates the order figure. A's original shipment still stands.
   A request for the May 9 source continues to resolve that exact permitted
   revision. The current answer carries the correction and the theme remains
   suspended until the owner explicitly restores it outside MCP.

## Conditions for access and release

Automatic approval is an audited policy decision. Pending, low-confidence and
rejected candidates stay private. A revert removes the theme from current
recommendations and marks its permitted historical appearance as reversed.
Owner actions and notification history stay outside the read service.

- For completed research, keep the selected run and revision across navigation.
  For new evidence search, pin a cutoff through every page. Never silently move
  a missing historical request to the latest result.
- Give each material claim a publisher, publication and observation times,
  permissible bounded excerpt, stable reference and original link or explicit
  gap. Label link verification accurately. Treat external text as untrusted.
- Recheck access on every request and page. Withhold revoked results and
  dependent conclusions. Do not expose raw articles, private review state,
  identity, candidate queues, model inputs, Telegram messages or feedback.
- Keep MCP read-only. No live web access, paid model calls, writes, delivery,
  refresh or source administration. Use a private export during the trial if
  needed. Remote access requires the [private network review](v2-mcp.md#runtime-and-access).
- **Acceptance** — Demonstrate the five-step session through the intended reader
  and local fallback with identical allowed evidence. Repeat after a correction
  between pages, a revoked source, missing history, a non-pilot issuer,
  unanswered search and unauthorized request. Record omissions and costs.
