# Research MCP · seven read-only tools

[Target architecture](discovery-engineering.md#target-architecture) · [Skills and delivery](discovery-interfaces.md) · [V2 today](v2-mcp.md) · [Cutover](discovery-migration.md)

**Target contract.** A client can ask about any retained period, including a
company that has never appeared in a report. All seven tools work against
permitted, versioned records with zero completed projections and zero prior
reports. The server computes rankings and comparisons locally. It cannot
generate reports, call models, refresh sources, send messages or change state.

## P0 research tasks

One authenticated Streamable HTTP service on the VPS. Mount the proposed catalog
at `/discovery/mcp` alongside the five legacy tools at `/mcp` during migration.
This keeps the two versions of `get_themes` unambiguous. Bind each client to
one catalog per request. Do not register both under the same agent namespace.

| Tool | Main arguments | Returns |
| --- | --- | --- |
| `rank_research` | `target`, `rank_by`, scope, period, optional `baseline` | Ordered items with IDs, metrics, denominators, eligibility, first distinguishing reason, evidence references, counterevidence, strongest omission and ranking version. |
| `get_events` | Event IDs or issuer, industry, theme, product or event type | Distinct events, cited fields, commercial milestones, validity, affected parties, independent origins and corrections. Multiple IDs support one bounded batch. |
| `get_themes` | Optional theme IDs, name or industry | Approved mechanisms, supporting and opposing events, first dates, changes in participation, business progression, unknown periods and cross-industry links. |
| `get_companies` | Issuer, ticker, industry, theme or product, optional role | Dated identity and industry, direct and strongest supported indirect paths, own disclosure, scale, inference, competing explanation and break condition. An empty private company lookup can return `subject_status=discovery_only` for one exact roster match. A theme can have no qualifying companies. |
| `search_evidence` | Topic or issuer with optional source and family filters, or exact citation references | Permitted passages with publisher, original URL or gap, publication precision, first observation, revision and role. Label independent reports. Exact lookup returns the cited version or a gap. |
| `get_timeline` | Company, theme or event, optional claim | Original rationale, earliest retained evidence, milestones, corrections, stronger or weaker conclusions, missing periods and next test. Page over history directly. |
| `get_changes` | Explicit `baseline` and end cutoff, optional scope | Both cutoffs, compatible additions, changes, closed claims, reversals, affected assumptions and gaps. Corrections include suspended and withdrawn claims outside the ranking. No inferred personal baseline. |

The first release supports public comparisons by date or permitted evidence pin.
For report checks, `get_changes(mode=corrections)` covers the requested scope
from the explicit baseline through the end pin, independent of current rank.
Include changed status and permitted identifiers even when the prior text
is no longer available. Withhold restricted details. Return `corrections_complete`
and a continuation cursor separately from any ranked page. The host privately
matches these identifiers to earlier reports. Never send personal history to MCP.

P1 adds richer attribution, contrary search via `search_evidence(mode=contrary)`,
peer measures via `get_companies(include_attention=true)` and investor-facing
hybrid passage ranking. Keep seven tools. Known opposing evidence is mandatory
from P0. Hybrid **deduplication** is already a P0 ingestion requirement.

## One time boundary per request

- **Period.** Supply a relative `window` or explicit UTC `start` and `end`
  covering `[start, end)`. Default to 30 days ending at `as_of`. The host
  resolves local days and daylight saving time. Reject conflicting arguments,
  empty or reversed periods, an end after `as_of`, future cutoffs and ambiguous
  symbols. Filter new developments by when the revision became usable.
  Display business and publication dates
  separately. An earlier period viewed with today's knowledge is distinct from
  a historical replay with `as_of` at the earlier cutoff.
- **First call.** Resolve `as_of` once, defaulting to now. Return an opaque
  `read_pin` covering the cutoff, committed evidence generation and applicable
  roster, permissions, ranking and search versions. Use a committed boundary
  shared by articles, events, approvals and links. A later backfill or approval
  cannot appear in this request. A timestamp or highest allocated ID alone
  cannot establish that boundary. A pin contains no result set.
- **Follow-ups.** Pass that pin to every call. Each uses a short read-only,
  repeatable-read transaction. Bind page cursors additionally to tool, filters,
  order and last key. Reject changed scope, tampering or expiry. Restart
  explicitly if needed. Do not mix generations. A deliberate comparison may
  supply an earlier baseline but may never read beyond the end pin.
- **Safety.** Enforce current rights, withdrawals and owner locks on every read
  and before delivery. Keep a later warning separate from historical evidence.
  Never disclose a revoked passage or a dependent conclusion through an old pin.
  Historical evaluation excludes later signals. Return a gap if a version is
  missing. Durable citation references outlive pagination tokens.

Every material claim links to its permitted revision, publisher, publication
and observation times, bounded excerpt and original URL or explicit gap.
Distinguish stored URLs from recently verified links. Exact lookups may
recover a permitted superseded passage with its correction clearly labelled.
Topic searches default to the latest eligible revision per distinct event.

Use a common response with `status`, `as_of`, `read_pin`, `period`, `versions`,
`coverage`, `gaps`, `items`, `corrections` and `next_cursor`. Distinguish a
complete empty result from partial, stale, unavailable or invalid requests.
Page sizes default to five, maximum 20. Bound batched IDs by the same limit.
Use up to 366 days per query, with explicit continuation over older timeline
history. Limit queries to 1,000 characters and quotes to 2,000 or the lower
permitted limit. Never truncate away qualifications, units or negation in a claim.

### Coverage of the requested dates

The offline reader reports `checked` for verified issuers with a permitted
successful interval on each enrolled primary feed overlapping the request
and no unresolved outage within it. A successful filings poll cannot repair
a gap in an issuer's press release feed. Migration 0018 appends the policy
key and permission start to the restricted coverage view. Existing grants
survive upgrade. An isolated downgrade recreates the old view and requires
reapplying its reader grant.
`covered_period` requires continuous coverage from the start up to the exclusive
end, using only observations available at the pinned cutoff. A changes request
starts at its baseline. A missing interval makes the result partial, including
a quiet period with no items. Available corrections remain visible. Later
catch-up does not repair an earlier read pin. Exact citations are checked
individually against current permissions. For staggered polling, freeze the
requested end at the common covered-through time with a later observation
cutoff. A request through the current instant stays partial during any lag.

For an on-demand daily brief, the reader can also return
`coverage.covered_through` when **every** verified issuer's expected feeds
have uninterrupted, permitted coverage from the requested start. This is the
earliest end across those feeds. Missing starts, internal gaps, and outages
suppress it. The original read remains partial.

After scanning corrections through the request time, the host may use this
earlier end for company ranking if it falls within 15 minutes of the request
(three capture ticks). It keeps the original knowledge cutoff and read pin.
The ranking read must independently confirm full coverage of the shorter
period. Telegram labels the ranking end and pending interval. Fixed historical
cutoffs, scheduled reports, comparisons and weekly reviews keep their exact
windows. No public headlines are substituted.

The reader limits facts and support links to 2,000 each. Direct event reads
skip the theme join and discard history before the requested window. They
retain subsequent revisions through the cutoff to avoid resurrecting older
claims. Theme reads retain the supporting revisions even when older than
the window. An over-limit request returns a `bounded_scan` gap. High-volume
windows and wide theme joins still need load testing before rollout.

## Deterministic ranking contract

**Ranking B** is the only ranking implementation inside MCP. Compute it on
demand over deduplicated records at the pin. Reject unsupported combinations.
Use normalized identifiers as the final stable tie-breaker. The first policy
version uses the following orders from left to right.

| Target | Default order | Other allowed `rank_by` policies |
| --- | --- | --- |
| `industries` | `breadth` — fraction of checked issuers with materiality ≥2, then highest assessed impact | `materiality` |
| `themes` | `momentum` — meaningful change, commercial progression, independent issuer count, comparable 7-day change, persistence and recency | `breadth`, `novelty` |
| `companies` | `research_priority` — supported theme-company cases by disclosed scale, independent developments, explicit exposure and recency | `materiality`, `novelty` |
| `events` | `materiality` — eligible impact, independent support, then recency | `novelty` |

**B v1 sort keys.** Evaluate each row left to right, highest first. Unknown
sorts after measured values at each key. Final ties use ascending stable IDs
including issuer and claim for company cases. Return the actual key values.
An alternate policy prepends its key, then uses the default tuple.

- **Materiality** uses a recorded eligible assessment, or the maximum eligible
  assessment among the linked events for a company or industry. No imputation.
  Industry breadth requires complete coverage and at least five checked issuers.
  Theme breadth counts distinct issuers with independent supporting events.
- **Momentum** prioritizes a material change over none. Count distinct commitments
  with a changed commercial stage in 30 days, then independent issuers, absolute
  change in participating issuer count across comparable adjacent weeks, and
  covered weeks with a material development in the last 90 days. Show the sign,
  mixed signals and [denominators](discovery-data-design.md#momentum-and-comparison-windows)
  separately. A loss of participation can deserve attention.
- **Company priority** uses an ordered scale category alone for its first key.
  Impact with a cited comparable denominator precedes a disclosed commitment,
  then unknown scale. Never sort raw amounts from different bases. Next count
  independent developments and prefer disclosed exposure over inferred exposure.
- **Support** for an event counts distinct independent origins after reprint
  collapse. **Recency** uses the latest usable material revision time.
  **Novelty** places first qualifying appearances since a comparable baseline
  ahead of changed cases, then unchanged cases. Require that baseline explicitly.
  No policy can promote a withdrawn claim.

For a daily brief rank eligible company cases across industries. For a weekly
review rank approved themes. Use pages of ten for both. Each item includes
enough evidence for a safe deterministic brief. The host freezes up to ten
eligible candidates after private repeat checks and any bounded refill.
The agent can inspect other permitted records through the six other tools.
[Ranking C](discovery-interfaces.md#ranking-and-report-generation) operates
only after retrieval. No free-form SQL, model scoring or arbitrary weights.

## Existing clients and access

| Current tool | Replacement for new work |
| --- | --- |
| `get_market_changes` | `rank_research`, `get_changes` and `get_events` |
| `get_company_timeline` | `get_timeline` |
| `get_event_evidence` | `search_evidence` with exact references |
| `get_signal_history` | Dated timeline and comparisons. Read archived V2 scores as recorded, never recreate missing scores. |
| V2 `get_themes` | Discovery `get_themes` and `get_companies` |

V2 follow-ups retain the original run, event and revision. New clients require
no run or report ID. Keep raw provider data, private candidates, owner actions,
ratings, memory, prompt text, chat IDs and credentials outside the MCP role.
Grant reviewed views only. Limit request and response sizes and authenticate
initialization, discovery and calls. Keep VPS loopback and separate client
credentials. Remote Codex awaits Tailscale and a separate access review.

### Indirect supplier evidence

In the offline catalog, `get_companies` scoped to an approved theme and
`rank_research` for companies can include `indirect_path`. This is a
hypothesis about demand. It cannot supply a theme vote, rank bonus, customer
identity, contract, sales share or attention label. The daily and theme
previews retain the two source references together and explain the alternative
that the orders could relate to another project.

The [initial rule](../src/news_agent/discovery/exposure.py) recognizes
attributed orders received by a supplier alongside an independent buyer
placing orders or a manufacturer reporting shipments in the same product
and period. Roles come from the dated roster. A buyer's order takes
precedence over a manufacturer's shipment for the same path. Both endpoints
require their own eligible primary disclosure within the approved evidence,
current access, complete period coverage and precise publication times.
A role alone, a news mention or a similarity match cannot form a path.
A withdrawal, owner lock or revocation removes the affected hypothesis.

The rule abstains on unrecognized wording. Expanding to spending plans,
infrastructure and bottleneck suppliers, choosing among multiple suppliers
and measuring recall on independent news remain open.
