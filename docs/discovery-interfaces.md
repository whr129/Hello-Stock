# Dynamic reports and research skills

[Architecture](discovery-engineering.md) · [Seven MCP tools](discovery-mcp.md) · [Upgrade](discovery-migration.md) · [Evaluation](discovery-verification.md)

**Design target.** Scheduled and on-demand requests run the same versioned
skill against the same read-only MCP tools. The schedule supplies a time,
scope and intended channel. It never supplies a precomputed report. A user
can request any supported period even if scheduled delivery has always been off.

```mermaid
flowchart TD
    Schedule[Scheduled trigger] --> Host[Resolve skill, dates and private baseline]
    Request[Private Telegram request] --> Host
    Host --> Tools[Harness MCP adapter]
    Tools --> MCP[Seven authenticated reads]
    Data[(Dated events, themes and companies)] --> MCP
    MCP --> B[Ranking B and verified evidence]
    B -->|Enabled and funded| C[Ranking C selects and explains]
    C --> Check{Valid citations and selection?}
    Check -->|Yes| Report[Validated report]
    Check -->|No| Template[Deterministic B template]
    B -->|Baseline or model unavailable| Template
    Template --> Report
    Report --> History[Private report history]
    History --> Reply[Requested reply]
    History -->|Opted in and eligible| Outbox[Scheduled outbox]
```

## Skill catalog

The repository contains proposed **application skills**. They require the
new catalog and host integration. They are separate from Telegram's existing
`/skills` command. Package these exact files with the application at build time.
Use a fixed registry keyed by skill name and content digest. Reject unknown
versions and never resolve file paths or instructions from article text.

| Skill | Entry and scope | Result |
| --- | --- | --- |
| [Daily research](../skills/daily-research/SKILL.md) | Schedule or requested interval. Rank company cases globally. | Corrections first, zero to two distinct ideas, risk and next question. |
| [Weekly review](../skills/weekly-review/SKILL.md) | Schedule or any requested week. Rank approved themes. | Up to five changes with comparable breadth, progression, opposition and gaps. |
| [Theme research](../skills/theme-research/SKILL.md) | Broad discovery or named theme. | Dated mechanism and supported direct or indirect exposure. A theme may have no beneficiary. |
| [Company research](../skills/company-research/SKILL.md) | Named issuer and period, even outside the shortlist. | Milestones, commercial significance, contrary evidence and next test. |
| [Research follow-up](../skills/research-followup/SKILL.md) | Exact message reference or explicit comparison. | Cited original claim, later correction or dated difference. Never switch to a newer article silently. |

Route confirmed message replies first, command aliases second and natural
language last. Resolve calendar boundaries in the configured time zone.
On demand, default to the current local day or trailing week. Honor explicit
dates and use the period end as the historical knowledge cutoff unless the
owner asks for today's interpretation. Scheduled briefs cover the interval
since the last compatible confirmed delivery, including overnight changes.
Without one, start with a labelled first view. Keep ordinary chat, web,
memory, administration and existing urgent alerts separate.

## Ranking and report generation

**B is the P0 baseline and fallback. C is the intended report experience.**
These are selection methods, independent of the release and deduplication labels.

1. **Fix the cutoff.** The host calls [the discovery catalog](discovery-mcp.md#p0-research-tasks)
   through the existing [harness adapter](../src/news_agent/harness/mcp.py).
   Carry the first `read_pin` through all subsequent calls. Use at most five
   calls per interaction, including retries. Batch IDs. Preserve call, byte,
   time and token limits. If the budget runs out, report gaps explicitly.
2. **Protect corrections, then rank.** Daily and weekly plans call
   `get_changes(mode=corrections)` first. Use the host-resolved compatible
   baseline, or the period start for a labelled first view. Check affected
   historical claims even if they are now suspended or absent from the top
   ten. Page corrections to completion before selecting ideas. Preserve
   known corrections on partial results and flag what remains unchecked.
   Call `rank_research` with the same pin. The host removes repeats privately
   and refills from subsequent pages until ten distinct eligible cases, end
   of results or the five-call limit. On exhaustion before completion, mark
   the scan partial and withhold routine delivery. Freeze the same eligible
   shortlist for both methods. B renders the first eligible items with a fixed
   template and zero paid calls. Narrow lookups can skip ranking.
3. **C evaluates the same shortlist.** Pass up to ten eligible candidates,
   a skill and permitted evidence to the main agent. It can inspect details,
   abstain or reorder with a reason. Return selected IDs, changed assumption,
   cited claims, risk, next question and strongest omitted alternative. It
   cannot add an unranked idea, approve a theme, change computed metrics or
   suppress a correction. Explicit company queries remain unrestricted by rank.
4. **Validate outside the model.** Verify membership, distinctness, dates,
   amounts, evidence links, current rights, suspensions and output limits.
   Render source links from stored citations only. Treat excerpts as data.
   For missing model access, timeout, budget exhaustion or invalid output,
   use B from the same still-authorized inputs and record why. A valid
   abstention is final. Denied, stale or incomplete evidence cannot be rescued
   by switching models or readers. Return an explicit gap and withhold routine
   delivery. Show urgent corrections even if no new idea qualifies.

Use one [harness](harness.md) with read-only discovery capabilities in both
scheduled and interactive profiles. Bind logical names to `mcp.discovery.*`
in the registry and enforce a per-skill allowlist in code. A Markdown skill
cannot grant privileges. Check at build time that every tool named by a skill
exists in its allowed set. B runs through a fixed tool plan and template without
an LLM. C uses the same initial plan with bounded additional investigation.
No ambient web, memory, arbitrary SQL, raw articles or send capability.
Model spending requires a prior reservation against the shared discovery
budget. MCP reads themselves cost zero provider dollars.

## Telegram activation

The requested daily and weekly skills support C. The scheduler, deterministic
operator preview, public headline lookup and narrow research queries are
unchanged. The main agent uses the verified skill text and a strict
[response schema](https://developers.openai.com/api/docs/guides/structured-outputs/). It returns positions, one reason code and the first omitted position.
The host binds those positions to the original cards. Raw model prose, article
URLs, correction text, internal references, read pins and chat history stay out
of the selection exchange. Only the authorized excerpts and research fields
needed for selection go to the model.

1. Keep `DISCOVERY_RANKING_LAUNCH_JSON` empty until the
   [paired evaluation](discovery-evaluation.md#ranking-b-versus-c) passes for
   each enabled skill and production spend is approved. A recorded replay
   exercises the integration without proving a quality gain.
2. Use the private issuer configuration with the enrolled roster and reviewed
   model rights. In the bot-only environment, supply a
   [RankingLaunch](../src/news_agent/discovery/ranking_c.py) JSON object.
   Set `validated_skills` to the passing subset of `daily-research` and
   `weekly-review`. Set `approved`, `database`, `roster`, `monthly_usd` and
   [pricing](../src/news_agent/discovery/provider.py). The priced model must
   match the main agent. Record reviewed and expiry times, policy, input,
   output and cache-write rates per million. Never put credentials in this JSON.
3. The shared production ledger enforces the approved allowance up to $5 per
   UTC month. When automatic approval is configured, both allowances and
   databases must match. C stops at 80% usage. Uncertain charges block new
   reservations. No automatic retries. The existing alert budget stays separate.
4. Restart the bot and verify `/status`. Clear the setting and restart to return
   to B. No database migration, notification change or MCP grant is required.

Daily C uses four MCP reads. Weekly C uses a fifth to resolve up to 20 exact
supporting references in one batch. If pagination or evidence volume would
exceed that budget, keep B. After the model attempt, rerun corrections and
ranking with the original pin. Changed or unavailable evidence blocks routine
selection even if the provider failed. Log policy, status and fallback code
without request bodies.

## History without periodic snapshots

Persist a private record only for an actual report. Keep the request ID,
period, knowledge boundary, policy and skill versions, B or C and fallback
reason, selected IDs, exact event-field and passage references, permitted
rendered text, costs and creation time. Track delivery attempts and receipts
separately. Link each confirmed Telegram chunk to its items and citations.
Honor retention and revocation, including cached text. Never save the entire
ranked universe or require a report row to execute a new query.

- **Reopen** uses the saved authorized text and exact references. **Regenerate**
  issues a fresh request with the requested time boundary. Prose may differ.
- A historical pin identifies permitted data and versions, independent of
  a report row. Keep durable references for baseline comparison beyond
  cursor expiry. If the record cannot be reconstructed, show the gap.
- Resolve private IDs in the host. Only public time boundaries and permitted
  references cross MCP. Store evaluation manifests separately. Scheduled,
  requested and simulated runs have distinct idempotency keys. An on-demand
  answer cannot consume a scheduled slot or advance a scheduled baseline.

## Access and failure handling

Use the same typed serializer for MCP, CLI and authorized exports. The bot and
scheduler authenticate with distinct credentials against the loopback service.
Allow only a verified connection failure to use an explicitly configured, equally
restricted local reader with the same arguments and pin. Without such a reader,
report unavailable. Never fall back on invalid requests, malformed responses,
denials, revocation or an unknown error. Never retry a report through the old
snapshot builder. A model fallback and a transport fallback are separate events.

Codex can use a permitted offline packet until remote access is approved.
Include cutoff, version, expiry and bounded references. A copy cannot be
remotely revoked. After Tailscale and access review, connect Codex with its own
credential. Keep external valuation and competitive analysis separate from
stored evidence and outside automatic approvals.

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
| Since I investigated | Only an explicit owner save records the review point. If absent, offer a dated brief or explicit date with its label. Resolve privately to an allowed evidence boundary. |
| Since the last report | Last confirmed compatible report for that owner, channel, scope and schedule. A failed, partial or uncertain send never advances it. |
| This week or weekend | Group new, stronger, weaker, mixed and closed cases. Carry unresolved milestones once, omit unchanged narratives and return at most five supported themes on demand. |
| Source or details | Resolve chat, confirmed message, item, event revision, field and exact passage. Disambiguate a multi-item report. Never replace an inaccessible citation with a fresh search. |
| Useful, Already knew, Irrelevant | One rating per owner and confirmed research item. Allow a separate factual-error report. Silence, reading and rating never save a review point. No automatic tuning. |

**Send path.** Begin in preview with no transport. Keep separate controls for
approval notices, daily summaries and weekly reviews, all off by default. When
enabled, the scheduler owns the outbox. An interactive reply needs no scheduled opt-in. The bot owns authenticated actions.

**Weekly evaluation.** The host appends a private, deterministic
[quality and market review](discovery-monitoring.md#recurring-review-and-telegram)
to the same weekly message. Combine the prior month's matured outcomes once
per confirmed period. Keep review metrics, price files and private ratings
outside MCP and the model. A missing review cannot become a positive verdict.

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
