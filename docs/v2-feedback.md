# Private alert usefulness feedback

Apply migration `0009_alert_feedback` before enabling `V2_FEEDBACK_ENABLED`.
The flag defaults off. The dispatcher first confirms and commits the alert delivery,
then adds **Useful**, **Already knew**, and **Irrelevant** buttons to its saved messages.
An unsuccessful button update never retries or changes the completed alert.

Callbacks are acknowledged promptly. Recording requires an enabled feature, a configured
private destination, matching Telegram user/chat identity, a confirmed delivered alert,
and a message ID in that exact delivery. Unknown, pending, expired, forwarded and
cross-chat messages cannot be rated. The database primary key `(delivery_id,
telegram_user_id)` makes concurrent or repeated clicks idempotent. The first response
wins; changing the selected button does not create a second rating.

`alert_feedback` is a private relation and is absent from MCP/public read allowlists.
Ratings do not change scoring, prompts, budgets, theme publication or delivery policy.
Recursive improvement remains future work. This release records ratings; cohort analysis,
policy comparisons and industry/error audits remain operator evaluation work.

Validation includes authorization checks, duplicate callback behavior, confirmed-send-only
button attachment, and an opt-in PostgreSQL concurrent-write test. Live Telegram UX and
production schema rollout require separate deployment checks. Disable the flag before
rolling the application back; migration downgrade removes the private feedback table.

## Offline policy and live feedback comparisons

Use the [offline shadow evaluator](v2-replay.md) to compare current and proposed
policies on the same independently labeled events. Its `post_launch` summary
uses confirmed deliveries and verified feedback. Export the confirmed delivery ID,
private destination and send time first so the denominator includes messages
without feedback. Match feedback on delivery ID and Telegram user ID. Map
`created_at` to `recorded_at` and `rating` to `label`. Mark a response verified
only after rechecking the recorded message ID, destination and delivery status.
Keep all identifiers out of shared summaries.

For independently audited events, set `outside_universe` from the dated roster
and `thin_industry` from the evaluation's frozen industry definition. The evaluator
lists missed critical outside events and irrelevant selections for thin industries.
Absent labels yield unavailable results. A lower alert count alone provides
no evidence of better quality. Live judgments and new operating thresholds
require a separate review.
