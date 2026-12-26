# Discovery readers, agent and Telegram

[Build order](discovery-engineering.md) · [Evidence model](discovery-data-design.md) · [Seven investor requests](discovery-mcp.md) · [Release tests](discovery-verification.md)

## One evidence service, two time references

```mermaid
flowchart LR
    S[Scheduler] --> Facts[(Permitted facts and passage revisions)]
    S --> Frozen[(Completed discovery reviews)]
    Facts --> V[Restricted public views]
    Frozen --> V
    V --> Read[Shared read functions]
    Read --> Local[CLI and restricted local fallback]
    Read --> MCP[Authenticated MCP]
    MCP --> Agent[Codex Finance]
    MCP --> Bot[Private Telegram adapter]
    Local --> Bot
    Private[(Owner state and receipts)] --> Bot
    Bot --> Action[Authorized owner actions]
    Action --> Private
    Action --> Policy[Approval and delivery controls]
```

**Review reads** resolve the most recent completed discovery review once. Pin
`review_id`, evidence cutoff, completion time, baseline and manifest versions
throughout navigation. A stale or incomplete review carries its actual coverage.
A requested missing review never advances to today's result. Keep current access
checks and the latest safety status separate from the historical answer.

**New evidence searches** may include eligible public releases before a review.
Pin an evidence cutoff, committed ingestion generation, search version and query
fingerprint on the first page. A generation is a sealed batch of committed
documents. A later commit with an earlier timestamp or a smaller allocated ID must
not enter a page. Return the latest revision known then per event, with explicit
corrected, withdrawn and unpublished-in-review states. A new search can select
a later revision. A citation lookup must return the referenced version or a gap.

## Proposed MCP contract

Keep all [five existing tools](v2-mcp.md) and V2 arguments, limits, run IDs and
response shapes. Do not write discovery reviews as new V2 projection runs. A
newer row could change the answer to an old client's unqualified “latest” read.
Use the same server, authentication and typed dispatch. Expose five discovery
tools as a separately enabled group. Compose the final two P1 capabilities
through explicit options rather than adding near-duplicate tools.

| Product task | Proposed call and required inputs | Result contract |
| --- | --- | --- |
| P0 discover | `discover_emerging_themes(review_id?, as_of?, scope?, view?)` | Default weekly view needs no hints. Return 0–5 approved themes across industries, cutoff, denominators, progression, first dates, contrary events and window gaps. `view=daily` returns the frozen 0–2 ideas and corrections first. |
| P0 trace | `find_beneficiaries(review_id, theme_id, role?)` | Direct and strongest indirect paths, factual and inferred edges, disclosed scale, competing candidate, uncertainty, risk and next test. An empty supported set is valid. |
| P0 find and verify | `search_evidence(issuer_or_topic, start?, end?, source_kind?, family?, limit?, cursor?)` | Search dated permitted passages. P0 uses exact and lexical lookup. P1 adds hybrid and context ranking. Exact mode accepts only a server-issued citation reference with its original scope. |
| P0 revisit | `get_thesis_timeline(review_id, issuer, theme_or_claim, start?, end?, cursor?)` | Return original rationale, earliest retained evidence, each transition with citation and affected assumption, pending tests, missing periods, actual range and truncation. |
| P1 compare | `get_research_changes(baseline_review_id, review_id, scope?)` | Show both cutoffs and comparable facts, additions, strengthening, weakening, closures, unchanged assumptions and explicit gaps. Never infer a personal review point. |
| P1 challenge | `search_evidence` with `mode=contrary`, claim and issuer or theme | Identify affected assumption, contrary passage, effective date, supersession and uncertainty. A separate later-update lookup never contaminates a prior cutoff. |
| P1 compare attention | `find_beneficiaries` with `include_attention=true` and optional issuer | Return dated measures, peer rules, counts, medians, exclusions, contrary signals and missing values. No standalone price or trading advice. |

**Response fields.** Return `status`, `as_of`, `review_id` when applicable,
`coverage`, `gaps`, `versions`, `items`, `corrections` and `next_cursor`. Distinguish
complete with no qualifying result, incomplete, unavailable, stale and invalid
requests. Each factual assertion resolves to an opaque revision and passage
reference with publisher, original URL or gap, link status, publication precision,
observation time, permitted excerpt and fact role. Label excerpts as untrusted.
A pin to an old fact may include a clearly separate warning about its present
withdrawal. Deny revoked evidence and dependent conclusions even on old pins.

**Limits.** For new search default to 30 days and five results. Allow 366 days
and 20 results per page, a query up to 1,000 characters and at most 2,000
characters per quote subject to tighter rights. Page the thesis ledger directly
by time and stable ID across older periods. Use keyset continuation bound to
scope, cutoff, generation, filters, ordering, access version and last result.
Reject tampered or incompatible continuations. On changed permissions return
an explicit restart or unavailable status, never a silently shifted result.
Reject future cutoffs and ambiguous tickers. Expose no raw SQL, IDs of denied
rows, credentials, private reviews, ratings, prompts or model input payloads.

**Security and parity.** Grant the non-owner reader only the new vetted views in
addition to its existing narrow V2 grants. No membership in the writer role.
Keep private state and candidate tables inaccessible. Use read-only repeatable
reads, bounded statements and response sizes. Apply the same typed serializer to
CLI, export, MCP and fallback. Fallback is allowed only for transport failure,
using an equivalent restricted reader and the same pinned arguments. Authentication,
access denial, invalid input and revoked results never trigger fallback. Keep the
server on VPS loopback. Remote Codex use waits for a separately reviewed Tailscale
connection and distinct credentials. No tool can fetch a URL, call a model, refresh,
rate, approve, spend or send.

## Main agent and Codex handoff

1. Give the existing main agent a discovery read capability. Route evidence replies
   by confirmed message ID first, explicit commands next, then natural-language
   research intents. Preserve existing command aliases, general questions, web
   search, source administration, runtime diagnostics and memory. Avoid parallel
   agents with different evidence clocks.
2. A broad question starts with discovery. Carry the pin into beneficiaries,
   retrieve exact passages, look for contrary evidence and compare with the explicit
   baseline. Ask for clarification when several subjects fit. Stop on missing access
   or history. Limit one interaction to five tool calls before offering continuation.
   Disable hidden web, memory and paid re-ranking on the evidence path.
3. Return the material change, distinct dates, exposure chain, why selected,
   alternative, strongest objection, next test and a financial question. Identify
   assumptions separately. Withhold unsupported claims, invented links and trade
   instructions. On a quiet complete day use “No new idea met the evidence
   requirements.” On failure use “Review incomplete” with the gap.
4. Until remote access is approved, export the same permitted packet privately
   on demand. Include cutoff, version, expiry and bounded citations only if export
   rights permit. An exported copy cannot be remotely revoked. Prefer references
   for sensitive sources and reject expired packets on reuse. Codex Finance
   adds economics, competition and valuation separately. Its external findings
   never update approved evidence automatically.

## Owner state and delivery

**Private controls.** Provide an operator CLI for preview and recovery before
Telegram. Add private buttons for Revert, Pause all and Restore with the exact
mechanism and expected version, and a separate Resume action. Check the configured
private owner, chat, confirmed receipt and action version server-side. Reject stale
or replayed callbacks. Require explicit confirmation of the current evidence for
Restore. Never expose these writes through MCP. Record per-action time, reason
and result separately from public facts. Bind an opaque action token to the
locked theme version, current support digest and fresh revalidation decision ID.
On Restore, compare all three under the theme lock, check the current owner
and permissions, consume the token once and reject any mismatch. An old
positive vote cannot clear a newer suspension.

| Intent | Baseline or side effect |
| --- | --- |
| Since I investigated | Only an explicit owner save records the review point. If absent, offer a dated brief or explicit date with its label. Resolve privately to an allowed public reference. |
| Since the last report | Last confirmed compatible report for that owner and channel. A failed, partial or uncertain send never advances it. |
| This week or weekend | Group new, stronger, weaker, mixed and closed cases. Carry unresolved milestones once, omit unchanged narratives and return at most five supported themes on demand. |
| Source or details | Resolve chat, confirmed message, item, fact and exact revision. Disambiguate a multi-item report. Never replace an inaccessible citation with a fresh search. |
| Useful, Already knew, Irrelevant | One rating per owner and confirmed research item. Allow a separate factual-error report. Silence, reading and rating never save a review point. No automatic tuning. |

**Send path.** Begin in preview with no transport. Keep separate controls for
approval notices, daily summaries and weekly reviews, all off by default. When
enabled, the scheduler owns the outbox. The bot owns authenticated actions.

- One first-approval intent per owner and stable mechanism, even with 20
  separate approvals in a day. Each gets its own compact notice with mechanism,
  why it passed, uncertainty, evidence action and owner controls. No arbitrary
  daily ceiling. Honor provider pacing and quiet hours. Expire stale positives
  with a recorded reason. Re-evaluate rather than send a backlog blindly.
- Prioritize material corrections to previous claims even without new ideas.
  Bundle compatible corrections and preserve unresolved changes on the next
  read. Combine or replace the daily summary on a weekly send day. No routine
  summary for a quiet or incomplete day. Keep citations behind the reply.
  A theme notice does not consume a research slot. A delivered fact does not
  earn fresh discovery credit again.
- Reserve a unique intent before I/O. Recheck owner, opt-in, pause epoch,
  authorization, active version and freshness immediately before dispatch.
  Persist uncertain state before sending. Record a confirmed provider receipt
  and item mapping before advancing the baseline. Retry known pre-send failures
  with backoff. Hold ambiguous sends for reconciliation, never blind retry.
  One intent per theme is enforceable. Exactly-once delivery over a network
  with a lost acknowledgment cannot be guaranteed.
- Pause all blocks new discovery approvals and proactive research sends.
  Continue capturing evidence, invalidating claims, serving permitted reads and
  running existing market alerts. A message already handed to Telegram cannot
  be recalled reliably. Cancel pending positives on revert and retain corrective
  context for confirmed or ambiguous sends. Resume revalidates pending items
  and never clears a withdrawal or veto lock.
