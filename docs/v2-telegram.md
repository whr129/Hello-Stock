# V2 Telegram cutover

The [owner guide](telegram-upgrade.md) covers the new research commands.
With the bot-only discovery token configured, `/research` and `/themes` use
the new skills. `/changes`, `/timeline`, `/signals`, old replies and delivery
remain on the archived V2 reader. Scheduled V2 scoring and snapshot creation
are retired. The routing below describes the compatibility path when the
new handler is disabled.

Hello Stock supports one private Telegram user. Set `TELEGRAM_OWNER_USER_ID`
to your positive user ID. The sender and private chat must match that ID, including
for V2 reads and feedback. Groups are excluded. Configure delivery separately.
Daily, market and runtime destinations must each match the owner when used.
A mismatched channel is blocked. A zero market target can reuse the explicit daily
target. Neither the owner ID nor an incoming conversation opts you into messages.

For existing installations with the owner unset, all positive delivery IDs must
agree. A single daily or market recipient can access enabled V2 research. A
runtime-only recipient cannot. Conflicting positive IDs block access and
delivery, even if one channel is disabled. Only the configured owner can invoke
the supervisor, including general chat and administration.

`V2_TELEGRAM_ENABLED` and `V2_REPORTS_ENABLED` default off.
Memory listings and administrative replies are excluded from new conversational
context. Forgetting a saved fact preserves independently authored conversation history. With both switches enabled, `/research`, `/candidates` and
`/researchstatus` read completed changes. `/signals MU` and `/research MU`
read the same stored timeline as `/timeline MU`. Administrative commands and
general conversation keep their own routes.

- `/changes` renders industry → company → attributed event from a completed run.
- `/timeline MU NVDA` shows the latest page for up to three tickers. Follow the
  printed `/timeline MU --page RUN_ID OFFSET` to see older events on that run.
  API and MCP callers can set `newest_first=true`. Their default remains chronological.
- `/themes` requires discovery publish mode and only returns published snapshots.
- Reply to a confirmed original report or alert with “source?”, “why MU?” or
  “what changed?” to inspect its saved evidence. Multi-event chunks require a ticker.
  Missing references never silently switch to a newer story. Follow-up responses do
  not themselves become saved reply targets in this release.

Routine navigation uses no model calls. MCP failure falls back to the same local
read functions and labels the outage. Original source URL buttons carry no private
Telegram identifiers. Links are explicitly unverified unless separately checked;
missing links, missing assessments, stale runs, and incomplete coverage remain visible.
“Why” currently shows the saved score formula/probabilities and supporting evidence;
free-form company analysis continues through the existing main-agent route.

## Interactive model

`MAIN_AGENT_MODEL` defaults to `gpt-6-luna` even when left blank. It controls chat,
answer review, and the default for interactive research and general web searches.
`GENERAL_SEARCH_MODEL` and `RESEARCH_WEB_MODEL` still override their respective
services. Company web lookup tries the research override before the general one.
An explicit harness agent model wins for that agent. If using the example TOML,
set `MAIN_AGENT_MODEL` in the environment because the example reads it directly.

Chat Completions uses `reasoning_effort=none` for Luna function calls. Responses
web searches request the same effort to keep room for cited answers within
the existing output limits. Tool calls and search content can cost more than
the chat itself. See the [paired evaluation](../reports/eval/telegram-luna.md).

`OPENAI_MODEL` remains separate for background work, including memory consolidation.
Alert assessment keeps the Decisions API. No web feature is enabled by this change.
To roll back the interactive model, set `MAIN_AGENT_MODEL` to a supported previous
model and restart the bot. Review any explicit search or harness overrides as well.

## Delivery and recovery

Only urgent events can trigger a market alert. Scheduled research delivery
remains disabled. The retained V2 summary renderer supports archived runs and
existing receipts. Its sender requires a run from the local report date and
rejects future cutoffs. Saved summaries show selected company
headlines, changes, assessment status and coverage gaps. It leaves out excerpts, source links and scoring details.
Reply to the original summary with “source” plus the ticker to retrieve the
saved revision with up to three source links and short attributed excerpts
when available. For a single-event message, “source?” is enough. Alert replies
return the saved alert text. Keep daily delivery off until its separate rollout is approved.

Daily report text, exact chunks, included event IDs, run cutoff, universe/scoring
versions and renderer version are saved before sending. Retries reuse the saved
payload. The comparison baseline is the last completed daily report for the same
chat, timezone and renderer. A different universe/scoring version or missing prior
report produces “baseline unavailable”. Report selection is bounded to five industries
and two companies per industry; absence from that selection is not a market conclusion.
Only completed deliveries advance the baseline. Ambiguous sends require reconciliation.

Validation covers disabled routing, private-chat authorization, publication gating,
pinned rendering, corrections, missing source links and legacy delivery behavior.
Live Telegram, model quality and production deployment are separate operator checks.

Every daily report requires a positive configured private chat ID and explicit opt-in.
Retry the original saved chunks only for the original recipient. Renderer
`daily-summary-v1` starts a new comparison baseline. Interactive views keep
`industry-v2.1`. Comparison uses only the prior delivered event IDs.
Cleanup retains unresolved `sending` and `unknown` daily runs.
A V2 report uses the same destination rules. It never chooses a
destination from recent conversations. Reports save per-chunk event IDs and the
exact revision, ticker mapping and run ID. Follow-ups use that recorded version.
The optional comparison reads the latest completed run separately.

If confirmation is lost, the daily run keeps the delivery status `unknown`.
Automatic retry and production promotion remain blocked until the operator
reconciles Telegram against the last confirmed chunk in the saved report.
Review the recipient, content, message IDs and confirmed count before resuming.
Do not clear an unresolved send merely to allow another deployment.
