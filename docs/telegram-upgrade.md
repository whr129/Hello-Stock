# Telegram upgrade plan

Status — proposed chat integration. Deployment of discovery workers and publication are separate release steps. This plan preserves the [full migration backlog](discovery-migration.md) and [evaluation plan](discovery-pilot.md).

Use one conversational agent with the five existing research skills and a restricted tool set. Keep source collection, deduplication and theme approval in the scheduled data pipeline. The agent retrieves and explains their results through MCP. This gives the owner one place to request reports, inspect evidence and test the system.

```mermaid
flowchart TD
    Chat[Private Telegram message] --> Host[Owner check, reply reference, dates and intent]
    Host --> Control[Explicit owner control]
    Control --> State[Versioned pause, revert or restore]
    Host --> Agent[One conversational agent]
    Agent --> Skill[Select an existing research skill]
    Skill --> Tools[Restricted MCP tools with one read pin]
    Tools --> Data[(Events, themes, companies and evidence)]
    Tools --> B[Deterministic ranking and report B]
    B --> C[Optional agent selection and explanation C]
    C --> Validate[Validate claims, dates, citations and selection]
    B --> Validate
    Validate --> Reply[Concise reply with source and detail actions]
    Reply --> History[Save confirmed message references]
    History --> Host
```

## Existing and proposed behavior

The current [handler](../src/news_agent/bot/handlers.py) tries the V2 research routes before the general supervisor. The [V2 routes](../src/news_agent/v2/telegram.py) include `/changes`, `/timeline`, `/themes` and report aliases. They still read completed V2 projections. The [discovery report runner](../src/news_agent/discovery/reports.py), [skill registry](../src/news_agent/discovery/skills.py) and [private preview CLI](../src/news_agent/discovery/preview.py) exist, but are not connected to Telegram.

| Surface | Current capability | Upgrade |
| --- | --- | --- |
| Commands and help | Handlers exist. The last live audit found no default command menu. | Register supported commands and show enabled capabilities, data cutoff and how to test them. |
| Daily and weekly research | V2 completed-run reads. Daily delivery paused. | Generate on demand through the discovery skills, even with no previous report. |
| Company and theme questions | Existing research tools and V2 views. | Use dated company, theme and event relationships through the discovery catalog. |
| Evidence follow-up | Saved V2 reply references. | Preserve those references and add exact discovery citations for new messages. |
| General conversation | Existing main agent with web, memory and administration tools. | Reuse that agent. Select a restricted research profile for stored research requests. |
| Owner controls | Discovery control rehearsal exists. | Add production handlers with version checks and confirmed receipts. The model cannot execute these through research MCP. |

## Design choices and tradeoffs

| Choice | Benefit | Cost or limit |
| --- | --- | --- |
| One existing agent plus skills | Reuses conversation, tools and operational tracing. One response path is easier to test. | The host must select a bounded capability profile for each request. Giving every request all tools increases accidental cross-use. |
| Deterministic B available first | Commands and reports remain usable without paid generation. Repeated requests can be compared directly. | Prose and selection are less flexible. |
| Optional C over the same B shortlist | The agent can explain, abstain or reorder supported candidates. | Requires paid calls and paired evaluation. Invalid output or model failure falls back to B. |
| Separate deterministic owner controls | Revert and pause work during model outages. Exact versions prevent stale buttons changing a newer theme. | Small explicit control handlers are still needed alongside the agent. |
| Multiple conversational agents deferred | Avoids additional handoffs and duplicate context for this private bot. | Reconsider only if measured failures show a task benefits from independent execution. |
| Python and current harness retained | Smallest integration with the deployed service and tests. | A Go or Rust rewrite remains a future optimization, justified by measured runtime cost. |

The agent may select a skill, resolve a clear request and explain retrieved results. Code validates owner identity, dates, tool arguments, citation references and the allowed output. Article text cannot grant capabilities. Autonomous theme approval remains a separate pipeline decision requiring three independent issuers and the approved Decisions policy.

## Skills and tool boundaries

Reuse the [five packaged skills](discovery-interfaces.md#skill-catalog) and [seven MCP reads](discovery-mcp.md). Keep each skill's existing allowlist and five-call budget. Carry the first read pin through the whole interaction. The host owns message references, selected period and private review baseline.

| Skill | Main task | Main tools |
| --- | --- | --- |
| `daily-research` | Changes and up to two distinct company cases | `get_changes`, `rank_research`, `get_events`, `search_evidence` |
| `weekly-review` | Up to five supported theme developments | `get_changes`, `rank_research`, `get_themes`, `get_companies`, `search_evidence` |
| `company-research` | A named company's evidence and milestones | `get_companies`, `get_timeline`, `get_events`, `search_evidence` |
| `theme-research` | Mechanism, supporting events and supported exposures | `get_themes`, `rank_research`, `get_companies`, `get_events`, `search_evidence` |
| `research-followup` | Original citation or change since a known boundary | `search_evidence`, `get_changes`, `get_timeline` |

Resolve confirmed replies first, commands second and ordinary language third. Ask when a company or reply target is ambiguous. Return coverage gaps and empty results explicitly. A current report cannot silently substitute for an unavailable historical view. A denied MCP request must remain denied through any local fallback.

## Owner chat acceptance checks

These are acceptance tests for the upgrade. Commands in this table are proposed where the current bot lacks them. Live tests use collected evidence. Correction and failure cases first run against isolated fixtures and must be labelled as test data.

| Send or do | Expected result | Failure to catch |
| --- | --- | --- |
| `/help` | Commands, enabled features and a short path to reports and evidence. | Advertising a disabled feature as live. |
| `/status` | Build revision, last collection time, source coverage, discovery mode and spending availability. | Private credentials, raw errors or a green status despite missing data. |
| `What changed today?` or `/research` | Same period and B inputs. Corrections first, then supported ideas or a clear empty result. | Requiring an earlier scheduled snapshot or inventing an opportunity. |
| `What changed this week?` or `/weekly` | Dated weekly review, independent breadth and opposing evidence. | Counting syndicated copies as independent issuers. |
| `Research company MU` or `/research MU` | Dated company findings and missing coverage. Named queries work outside the ranked shortlist. | Treating absent evidence as a negative finding. |
| `Research theme memory` | Mechanism and supported company relationships, with inference distinguished from direct evidence. | Recommending a ticker solely from keyword similarity. |
| Reply `Show me the evidence` to a report item | Original publisher, date, permitted passage and canonical link for that exact claim. | Returning a similar article or a later revision without saying so. |
| Reply to a report containing several items | Ask which item if the target is unclear. | Choosing an arbitrary company. |
| `What changed since my last report?` | Use the last confirmed compatible delivery, or explain that no baseline exists. | An on-demand preview advancing the scheduled baseline. |
| Ask for an explicit earlier date | Use that knowledge cutoff and identify missing history. | Including evidence first observed afterward. |
| Use Revert, then submit the same callback again | First action suspends the exact theme version. Replay causes no extra state change. | Restoring automatically on new evidence. |
| Pause, then request research | New proactive notices stop. Authorized reads remain available. | Pausing collection or existing urgent alerts without an explicit request. |
| Restore a suspended theme | Require explicit owner restoration and current evidence revalidation. | A stale positive vote overriding a withdrawal or owner veto. |
| Model unavailable or budget exhausted | Valid B report with a short fallback reason. | Hidden provider retries, invented scores or bypassing the budget. |
| Missing or revoked citation | State the gap. Preserve a known correction. | Using web search to replace an inaccessible stored source. |

An isolated chat test also checks a non-owner request, a stale button, a malformed date, a revoked read pin and an article containing tool instructions. Each must stop at its proper boundary without producing a new delivery or owner action.

## Implementation sequence

| Step | Scope | Exit check |
| --- | --- | --- |
| T1 · Discoverability | Add command menu, help and concise capability status. Preserve existing commands. | Owner can identify available features and data age from the chat. |
| T2 · Dynamic B reads | Connect `route_request` and `run_report` to the bot through a dedicated discovery reader. Wire all five skills. Persist confirmed message references. | Report, company, theme, weekly and exact evidence checks pass without model calls or prior report history. |
| T3 · One agent | Reuse the main agent for natural language routing and explanations within the selected skill profile. Enable C only for evaluated skills. | Paired B/C evidence, cost and usefulness checks pass. B remains available on provider failure. |
| T4 · Controls and notices | Replace rehearsal-only controls with production transactions. Connect approval notices and explicit pause, revert, resume and restore actions. | Restart, duplicate callback, withdrawal and uncertain-send tests pass. Each qualifying theme gets one approval notice. |
| T5 · Owner walkthrough | Run the chat checks above and record actual responses, citations, latency and failures. | Every required chat capability has a pass or an explicit data-dependent limitation. |

Keep the current V2 reply resolver for old messages during cutover. Give new reports their own versioned references. Scheduled reports can reuse the same skill runner after their separate rollout, and their delivery state must remain independent of requested replies.

## Data, evaluation and cost

The December 29 audit observed 103 issuer arrivals, all historical or pre-enrollment. Those rows cannot validate live discovery latency or prospective theme quality. Empty company or theme results are valid when the relevant data has not been collected or approved.

Test routing, citation parity, revisions, denials and owner controls deterministically. Use LLM-as-a-judge for usefulness and clarity against fixed evidence, with human review of failures. It cannot replace exact citation checks or establish market predictive value. Record latency from message receipt to reply, tool count, fallback rate, provider charges and owner ratings.

B uses local reads with no new provider charges. New discovery generation, embeddings, Decisions and C share the documented $5 monthly production ceiling. Isolated evaluation shares the existing $10 ceiling. Check remaining durable allowance before trials. Existing alert spending remains separate. Do not silently charge new research to the general chat budget.

## Pending work retained

| Item | Status |
| --- | --- |
| Telegram command menu, on-demand skills and owner controls | Pending T1–T5. No new sends in the data release. |
| [Automatic approval](discovery-data-design.md#prepared-automatic-approval) | Prepared. Activation pending verified source rights, complete issuer evidence, calibrated votes, reviewed pricing, private writer and transport. |
| Wider source coverage and approved optical roster | Pending in the data rollout. |
| Independent event inventory and 20-trading-day pilot | Pending. Required to measure usefulness and omissions. |
| Broader ranking C rollout and no-hint discovery evaluation | Pending. |
| Daily report delivery and weekly/monthly evaluation notices | Pending separate rollout. |
| 30/90/180-day market outcome tracking | Pending as observations mature. |
| Tailscale and remote Codex access | Pending. |
| Langfuse or another cost and observability platform | Pending. |
| Dedup E, recursive improvement, discovery source pool and Go/Rust rewrite | Future improvements retained. |

The [news worker](v2-capture.md#discovery-and-search) can collect private leads independently of this plan. It cannot approve a theme or trigger an alert.
