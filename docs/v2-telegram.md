# V2 Telegram cutover

`V2_TELEGRAM_ENABLED` and `V2_REPORTS_ENABLED` default off. Interactive v2 reads
require the configured private daily-report or alert chat and a matching Telegram
user ID. With both switches enabled, `/research`, `/candidates` and
`/researchstatus` read completed changes. `/signals MU` and `/research MU`
read the same stored timeline as `/timeline MU`. Administrative commands and
general conversation keep their own routes.

- `/changes` renders industry → company → attributed event from a completed run.
- `/timeline MU NVDA` accepts up to three tickers and pins one run for the response.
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

A v2 report requires a positive configured private chat ID. It never chooses a
destination from recent conversations. Reports save per-chunk event IDs and the
exact revision, ticker mapping and run ID. Follow-ups use that recorded version.
The optional comparison reads the latest completed run separately.

If confirmation is lost, the daily run keeps the delivery status `unknown`.
Automatic retry and production promotion remain blocked until the operator
reconciles Telegram against the last confirmed chunk in the saved report.
Review the recipient, content, message IDs and confirmed count before resuming.
Do not clear an unresolved send merely to allow another deployment.
