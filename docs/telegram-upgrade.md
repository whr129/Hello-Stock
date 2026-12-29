# Telegram research · Owner guide

Use the private owner chat. The bot replies when asked. Scheduled research,
approval notices and evaluation messages remain off. Existing urgent alerts keep
their own configuration.

## Five-minute check

| Send | What to check |
| --- | --- |
| `/help` and `/skills` | The private command menu and help show the research commands. Source, memory and runtime commands remain available. |
| `/status` | Image digest prefix, news poll time, source health, fresh issuer feeds, configured ranking skills, discovery spending and pending notices. |
| `/discovery` | Latest sweep, observations, exact copies, verified rewrites and new private leads. A successful sweep can find none. |
| `/evidence_today` or `Show today's market headlines` | Up to three unverified market headlines since local midnight, grouped by distinct company or topic matches. Open exact articles by replying to the list. |
| `/evidence NVDA` | Up to three distinct public headlines from the last seven days with publisher hosts, dates and links. These are unverified reports. |
| Reply to that result with `evidence 1` | Reopen exactly the first article. An inaccessible or revised article produces a gap. |
| Reply `Show me the evidence` to a result containing several items | The bot asks which number. Reply to the original result with `evidence 2`. |
| `What changed today?` or `/research` | Today’s corrections and eligible cases, or the specific reason ranking is unavailable. |
| `What changed this week?` or `/weekly` | Trailing seven local dates of theme developments. |
| `What happened with NVDA?` or `/company NVDA` | Company and dated milestones, subject to verified coverage. `/research NVDA` is also supported. |
| `Research theme memory` or `/theme memory` | Approved mechanism and supported companies. Use `/themes` for the ranked list. A private lead cannot appear as approved. |
| `/research yesterday` or `/research 2026-12-25` | The UTC cutoff reflects the end of that calendar day in the configured report timezone. |
| `/research 2026-02-30` | Clarification. No current report is substituted. |
| `What changed since my last report?` | Compare with the last compatible confirmed scheduled delivery. Requested views never advance it. |
| `/changes` and `/timeline NVDA` | Earlier V2 reports and company history remain accessible. Old alert replies retain their original resolver. |
| `Can you pull the stored research for NVDA?` | The chat model selects a bounded company lookup or asks for clarification. |

A healthy feed can still have no enrolled issuer evidence. Without a verified
roster, the daily, weekly, company and theme skills explain the gap. Use
`/evidence` for explicit public press searches and `/discovery` for private leads.
Neither command supplies independent votes, alters scores or authorizes a theme.
The explicit daily press lookup checks up to 150 recent opted-in headlines
against configured company names and sector terms. It never runs automatically
after a failed research read. A headline match provides a link to investigate.
It does not establish a company's exposure or a material change.

For a live daily request, the bot checks corrections up to the request time.
If polling trails by at most 15 minutes, it can rank the [fully covered
period](discovery-mcp.md#coverage-of-the-requested-dates) and show when that
period ends. A missing feed, a gap within the day or a longer delay still
blocks ranking. A new roster registered after midnight cannot cover that morning.

## How the single agent works

```mermaid
flowchart TD
    Chat[Private owner] --> Host[Verify sender, chat and receipt]
    Host -->|Old alert or report| V2[V2 resolver]
    Host -->|Explicit public article or health request| Local[Filtered read-only V2 query]
    Host -->|Research| Main[Main agent]
    Main -->|Command or recognized question| Plan[One research skill]
    Main -->|Free-form research| Choice[Bounded intent selection]
    Choice --> Plan
    Plan --> MCP[Private discovery MCP · one read pin]
    MCP --> DB[(Five restricted PostgreSQL views)]
    DB --> B[Check corrections and rank up to ten eligible cases]
    B -->|Enabled and authorized| C[Agent selects positions or abstains]
    C --> Check[Recheck the same evidence and cutoff]
    Check -->|Valid| Reply[Numbered owner reply]
    Check -->|Invalid selection with valid evidence| Default[B picks the first cases]
    Check -->|Evidence changed| Gap[Withhold routine cases]
    B -->|C off| Default
    B -->|Incomplete evidence| Gap
    Default --> Reply
    Gap --> Reply
    Local --> Reply
    Reply --> Refs[Save confirmed message ID, dates and exact references]
```

The [handler](../src/news_agent/bot/research_chat.py) uses the same
[main agent](../src/news_agent/agent/main_agent.py) as general chat. Recognized
requests route locally. On a free-form research request, the model can select a
skill and copy a subject from the question. It receives no evidence, saved
memories, administrative tools or message history during routing. General
web questions and administration retain their existing routes.

| Skill | Reads used |
| --- | --- |
| Daily research | `get_changes` before `rank_research` for up to two company cases |
| Weekly review | `get_changes` before `rank_research` for up to five themes |
| Company research | `get_companies` and `get_timeline` |
| Theme research | `get_themes` and `get_companies`, or `rank_research` |
| Follow-up | `search_evidence` with saved references or `get_changes` with a confirmed baseline |

The [catalog](../src/news_agent/discovery/skills.py) verifies packaged skill
digests and limits each request to five calls. A denied discovery read cannot
fall through to a public search. Only confirmed Telegram message IDs receive
saved references. They expire with runtime retention. Quoted press headlines
and URLs stay outside the model. Reopening a public link rechecks the current
source and revision. A missing citation never triggers a fresh search.

## Hybrid ranking

**B is the default.** It checks corrections first, then ranks up to ten distinct
cases. **C is optional** for owner-requested daily and weekly reports. The main
agent reviews the same shortlist in one tool-free turn. It can keep the order,
choose up to two daily companies or five weekly themes, or pass on all of them.
The host renders the original claims, risk, question and exact citations. A short
note identifies the selection reason. Corrections keep their own slots.

Check `/status` for configured skills. Ask `What changed today?` or `/weekly`,
then reply `evidence 1` to check the first displayed item. The order can change
under C. The exact source must follow the displayed item. A gap or a quiet
period never triggers a ranking call. `/evidence_today` remains a separate
unverified press lookup.

**Tradeoff.** C adds one paid request and a second check of the same MCP results.
A valid abstention stands. A refusal, duplicate request, invalid choice, timeout
or budget limit leaves B in charge if the evidence still passes. A repeated query
can therefore show B after C. A withdrawal or loss of display rights blocks
routine output. See [activation and limits](discovery-interfaces.md#telegram-activation).

## Private setup

1. Provision the [dedicated reader and private route](v2-mcp.md#opt-in-discovery-reader)
   in the MCP service only. Set `DISCOVERY_MODE=private` in `.env.mcp`.
   The scheduler retains its own writer settings.
2. Put the matching discovery bearer in `TELEGRAM_RESEARCH_MCP_TOKEN` in
   the bot-only `.env.telegram` with mode 0600. Keep the V2 token distinct.
   Set the explicit Telegram owner. Keep the existing loopback binding.
3. Restart the bot and MCP service using the [release checks](ci-cd.md).
   Verify the owner-scoped command menu and run the checks above. Never run a
   second Telegram poller. Removing the bot-only token and restarting restores
   the legacy routing. Clear the owner-scoped menu separately if rolling back.

## Data, evaluation and cost

The December 29 audit observed 103 issuer arrivals, all historical or pre-enrollment. Those rows cannot validate live discovery latency or prospective theme quality. Empty company or theme results are valid when the relevant data has not been collected or approved.

Test routing, citation parity, revisions, denials and owner controls deterministically. Use LLM-as-a-judge for usefulness and clarity against fixed evidence, with human review of failures. It cannot replace exact citation checks or establish market predictive value. Record latency from message receipt to reply, tool count, fallback rate, provider charges and owner ratings.

Routing recognized commands and running B incur no provider charges. A free-form intent selection can use one ordinary chat model turn. New discovery generation, embeddings, Decisions and C share the documented $5 monthly production ceiling. Isolated evaluation shares the existing $10 ceiling. Check remaining durable allowance before trials. Existing alert spending remains separate. Do not silently charge new research to the general chat budget.

## Pending work retained

| Item | Status |
| --- | --- |
| Production owner controls and notices | Pending. Rehearse pause, resume, versioned revert and explicit restore before enabling notifications. |
| [Automatic approval](discovery-data-design.md#prepared-automatic-approval) | Disabled. Activation pending verified source rights, complete issuer evidence, calibrated votes, reviewed pricing, a private writer and launch approval. |
| Wider source coverage and approved optical roster | Pending in the data rollout. |
| Independent event inventory and 20-trading-day pilot | Pending. Required to measure usefulness and omissions. |
| Ranking C activation and no-hint discovery evaluation | Implementation available. Paid evaluation and per-skill promotion pending. |
| Daily report delivery and weekly/monthly evaluation notices | Pending separate rollout. |
| 30/90/180-day market outcome tracking | Pending as observations mature. |
| Tailscale and remote Codex access | Pending. |
| Langfuse or another cost and observability platform | Pending. |
| Dedup E, recursive improvement, discovery source pool and Go/Rust rewrite | Future improvements retained. |

The [news worker](v2-capture.md#discovery-and-search) can collect private leads independently of this plan. It cannot approve a theme or trigger an alert.
