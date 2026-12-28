# Score a private discovery trial

This offline command reads three local JSON files and prints aggregate JSON.
It never collects data, spends money, changes policy or sends a message. Run the
[synthetic controls](manifest.json) from the repository root.

```bash
PYTHONPATH=src .venv/bin/python -m news_agent.evaluation.discovery.pilot \
  tests/evaluation/discovery/pilot \
  --manifest-sha256 3deb2c0312ea8a21b9e594b444c71dfc251a09c2f59e415b0d897f3779718706
```

Expect **inconclusive**. Of 20 scheduled sessions, one is missing, one failed
and one is incomplete. The recordings contain 13 verified quiet sessions, a
renamed repeat, an unrated first appearance and one missed reversal. The scorer
credits 1/5 displayed slots as useful and finds support for 9/10 claims. Two
sessions lack complete charges. Total cost and cost per useful discovery stay
unknown. These are invented accounting checks.

## Freeze the trial before collecting observations

1. Use a private directory under ignored `data/`. Keep review keys, source text,
   identities, messages, credentials, raw decisions and future returns out of
   these files. Use opaque identifiers. A new policy starts a new cohort.
2. Prepare [manifest.json](manifest.json) with `dataset` set to `prospective`.
   Record a timezone-aware `frozen_at` before the first New York trading date.
   Enter 20 distinct, increasing US trading dates from an **independently
   reviewed exchange calendar**. The scorer checks weekdays and derives each
   cutoff at 18:00 America/New_York, including daylight saving changes. The
   reviewer must verify holidays, closures and calendar completeness.
3. Pin immutable references for the calendar, protocol, 12–20 issuer roster,
   sources with rights and intervals, and versions including code, matching,
   model, prompts and ranking policy. Record the actual remaining shared
   evaluation allowance in `remaining_evaluation_usd` (at most $10). No new
   allowance is granted. Archive these referenced inputs and their hashes.
4. Run `sha256sum data/trial/manifest.json` once before observation. Preserve
   that digest independently in the private trial log. Bind both recordings to
   that same `manifest_sha256`. Seal their file hashes after blind review. A
   digest detects changes relative to the original pin. It cannot authenticate
   the date of registration, the referenced inputs or reviewer independence.

```bash
PYTHONPATH=src .venv/bin/python -m news_agent.evaluation.discovery.pilot \
  data/trial --manifest-sha256 "$PREREGISTERED_SHA256"
```

## Record the trial

Both files contain `rows`, one per observed or audited cutoff. Use timestamps
with a UTC offset. Missing rows stay missing, including when `rows` is empty.
Duplicate, future prospective or off-calendar cutoffs and mixed manifest pins
are invalid. Keep the other file's corresponding row even when a run failed.

- **[audit.json](audit.json)** holds the independent census before viewing
  selections. List all eligible canonical development IDs at each cutoff,
  including omissions, and every required reversal ID due then. Record
  `complete`, counts of `coverage_gaps` and unresolved `critical_failures`.
  Review all claims and corrections separately. Keep a required reversal in
  the audit even when its original card is absent from the shortlist.
- **[sessions.json](sessions.json)** preserves the actual output in display
  order, joined to blind judgments only after collection. Use `complete`,
  `quiet` (explicit zero slots), `failed` or `incomplete`. Retain any displayed
  slots and costs from partial failures. A completed empty selection is an
  abstention. Verified quiet requires a declared quiet session and a complete,
  gap-free census with no eligible development. Record handled `reversals`
  outside the daily limit of two slots. Late corrections cannot erase a miss.
- Give each slot a `card_id` and a blind `development_id` matched by mechanism,
  direction, period and underlying events. Reprints, different issuers and
  renames share the development key. A new commercial milestone can get a new
  key. Keep weekly summaries out of the daily sample. Assign the owner's first
  `rating` as `useful`, `already_knew`, `irrelevant` or null for silence. Count
  all `material_claims`, including uncited ones, and independently checked
  `supported_claims` or null for pending review.
- Supply actual `provider_usd` including failed calls, allocated `other_usd`
  for preparation, collection, data and infrastructure, and `review_minutes`.
  Use null for unknowns and zero only when measured. Keep estimates, token and
  cache counts, attempts and detailed invoices separately in the trial log.
  The fee check covers the recorded provider charges against the frozen
  allowance. Reconcile shared spending and permissions independently.

## Interpret the screen

A useful discovery requires an eligible, fully supported first appearance with
a Useful rating. Repeats consume slots and cannot repair a missing rating.
Useful share is confirmed first discoveries divided by **all displayed slots**.
It is a lower bound while ratings are pending. It requires displayed slots and
at least one eligible development from a complete, gap-free audit. Provisional
IDs still contribute to the census counts. Only unrated first appearances
block the rating check. Unrated slots include repeats. Evidence support uses all
material claims and is unavailable until reviewed. The unique eligible census
includes missed developments. Only fully reviewed appearances at the relevant
cutoff can count as verified. Unknown bills leave known subtotals visible.

Synthetic data, a missing sample, incomplete sessions or review, unknown costs,
gaps, missed or unexpected reversals and critical failures yield
`inconclusive`. Pause affected paths on any safety failure. Complete recordings
below 60% useful, at or above 10% repetition, below 95% support or over budget
yield `revise_or_stop`. The strongest result is `independent_review_required`.

Use the [existing evaluator](../README.md) for the **separate** untouched
approval benchmark and regression comparison, including distinct automatic
decisions, independent negatives, evidence timing and suspensions. Independently
audit the raw releases, canonical matches, omissions, first supported brief,
lag and safety. Complete the [release checks](../../../../docs/discovery-verification.md#release-decisions)
before considering any expansion. This scorecard cannot approve a release.
