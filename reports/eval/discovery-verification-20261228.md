# Discovery verification · 28 December 2026

[Product roadmap](../../docs/opportunity-discovery.md) · [Earlier cloud walkthrough](discovery-cloud-run.md) · [Trial protocol](../../docs/discovery-pilot.md)

**Decision.** Keep V2 on duty. Use the new code to test the evidence behind a
possible supplier benefit in private. A fresh observation, a repeatable
extraction, an approved theme and an investment outcome are different results.
No model or analyst has independently scored real discovery in this run.

## What changed

| PR | Capability and review result |
| --- | --- |
| [54](https://github.com/whr129/Hello-Stock/pull/54) | Offline evidence lifecycle, seven reads, five report skills and private previews. Withdrawals survive late reprints and changes to permission. Ten failures reproduced before the correction fixes. |
| [55](https://github.com/whr129/Hello-Stock/pull/55) | Dated archive replay. Earliest successful capture and earliest usability are tracked separately, even when retries finish out of order. |
| [56](https://github.com/whr129/Hello-Stock/pull/56) | Run on a dedicated public-only V2 snapshot in memory. Publication time of an amendment is distinct from the original timestamp retained by a feed. |
| [57](https://github.com/whr129/Hello-Stock/pull/57) | Rehearse a recorded proposal and independent vote. Unsupported production language, untracked fourth citations and impossible charges fail closed. |
| [58](https://github.com/whr129/Hello-Stock/pull/58) | Compare reports bound to the same verified issuer across publishers. Recheck the same URL rule and rights used at capture. No live suppression. |
| [59](https://github.com/whr129/Hello-Stock/pull/59) | Check each feed over the requested interval before declaring a quiet period or ranking an industry. A partial report retains authorized corrections beyond page one. |
| [60](https://github.com/whr129/Hello-Stock/pull/60) | Preserve all 20 expected sessions, including failed and missing runs. A missing eligible census cannot yield a zero usefulness estimate. |
| [61](https://github.com/whr129/Hello-Stock/pull/61) | Require two dated primary disclosures before explaining potential supplier exposure. Decline ambiguous multiline amounts. Both endpoints appear in the evidence trace. |
| P1 [retrieval](../../docs/discovery-p1.md#offline-packet-comparison) | Compare text, vector and hybrid passage selection at equal serialized limits, retaining qualifications and explicit gaps. |

The [migration runbook](../../docs/discovery-migration.md) starts at the V2
baseline. The new schema head is `0018_discovery_coverage`. Upgrade,
downgrade, re-upgrade and Alembic drift checks passed on disposable PostgreSQL
16 with pgvector. Upgrade retains reader permissions. Reapply the view grant
after an isolated downgrade. No production migration, live model invocation,
Telegram delivery, source admission or change to the network policy took place.

## What the data show

**Previously measured on the VPS.** In the [December 25 audit](data-infrastructure-20261225.md)
all nine direct sources had a successful poll within two hours. There were
two observations, one a revision. The only original arrived 43.3 hours after
publication. This cannot estimate typical delay. The nine issuer domains are
outside the permitted hosts on the cloud test machine. A failed network probe
here provides no new measurement of VPS uptime.

**Synthetic replay.** The [frozen pack](../../tests/evaluation/discovery/replay/README.md)
contains a late withdrawal and an old imported shipment. The original order
and withdrawal were both identified correctly once available. The import
never counts toward timely capture. A precision of 2/2 therefore coexists
with end-to-end recall of 2/3.

| UTC cutoff | Verified / independently listed revisions | Missed reversals | Median capture | p95 usable |
| --- | ---: | ---: | ---: | ---: |
| May 10, 20:00 | 1/2 | 0/0 | 60 s | 60 s |
| May 12, 20:00 | 1/3 | 1/1 | 60 s | 60 s |
| May 13, 20:00 | 2/3 | 0/1 | 90 s | 21 h |

The final p95 is the slower of just two observations. A V2 recording lacking
a processing clock reports unknown usability instead.

**Synthetic pilot.** The [20-session control](../../tests/evaluation/discovery/pilot/README.md)
intentionally fails readiness. The scorer kept 17 complete sessions including
13 verified quiet sessions. One session was missing, one failed and one was
incomplete. A renamed repeat consumes a slot. Only an audited first appearance
can earn usefulness credit. One slot was unrated.

```text
Synthetic pilot                         Observed   Proposed target
Complete sessions   █████████████████░░░   17/20    20/20
Evidence supported  ██████████████████░░    9/10    ≥95%
Verified useful     ████░░░░░░░░░░░░░░░░     1/5    ≥60%
Repeated slots      ████░░░░░░░░░░░░░░░░     1/5    <10%
Reversals recovered ░░░░░░░░░░░░░░░░░░░░     0/1    100%
```

Two cost records were incomplete. The trial total and cost per useful discovery
stay unknown. The fixture's simulated charges are unrelated to actual spend.
Real money spent on model calls in these checks was **$0**.

## What the research preview can say

The fictional optical example connects one manufacturer's shipments to a
supplier's own $12m order disclosure in the same product and quarter. The
connection is inferred. The two companies might be serving different
projects. Check whether the supplier later recognizes revenue. Neither a
specific customer nor an overlooked valuation follows from these two reports.
After withdrawal the positive case disappears. Revoked evidence cannot be
reopened on the old pin.

The [P1 comparison at equal byte limits](../../docs/discovery-p1.md#offline-packet-comparison)
found 3/4 required citations with text alone and 4/4 with hybrid retrieval at
768 UTF-8 bytes. At 512 bytes all three methods omitted a buyer's denial and
flagged incomplete opposition. Keep the denial available before drawing a
conclusion. The three questions, labels and vectors were hand-authored.
Byte size cannot establish a token saving, and vector retrieval alone matched
the hybrid counts in this control.

## Reproduce the synthetic checks

Use Python 3.12 with the development dependencies. The
[archive manifest](../../tests/evaluation/discovery/replay/manifest.json)
pins the original inventory and observations. The replay emits their digests
and the parser fingerprint. The control reported here used parser SHA-256
`d8123935f45d0f9dc66c8a0820b8a7e9742e0113b688d65727c36ad75e30db71`.
The session manifest fixes the expected dates and protocol. Run the [full
database suite](../../tests/README.md) separately on disposable PostgreSQL.

```bash
export PYTHONPATH=src
.venv/bin/python -m news_agent.evaluation.discovery.replay tests/evaluation/discovery/replay
.venv/bin/python -m news_agent.evaluation.discovery.pilot tests/evaluation/discovery/pilot \
  --manifest-sha256 3deb2c0312ea8a21b9e594b444c71dfc251a09c2f59e415b0d897f3779718706
.venv/bin/pytest -qs tests/unit/test_discovery_retrieval.py
```

## Next evidence required

1. Reconcile the identity, permissions and original publication archive for
   each pilot source. Use the [V2 adapter](../../tests/evaluation/discovery/replay/README.md#use-public-v2-observations-without-writing-a-text-export)
   with public records inside an isolated snapshot. A V2 archive label outside
   the permitted URL path or dated before enrollment invalidates that pack.
   Do not substitute polling success for this independent inventory.
2. Collect unseen pairs including buyer and seller accounts of the same deal,
   separate orders and corrected amounts. Compare exact, text and vector
   retrieval separately from the merge decision. Keep live decisions unchanged
   until precision, missed duplicates, latency and cost pass the [gates](../../docs/discovery-verification.md#p0-deduplication-benchmark).
3. Audit the recorded model against an independent sample before enabling
   providers. The proposal rehearsal groups existing product tags. Extra
   supporting events outside the three tracked witnesses cause a hold.
   Neither unguided discovery nor live model quality is established.
4. Freeze 12–20 eligible optical companies and a fresh 20-session calendar
   before prospective observation. Compare complete evidence time, approval
   time and first cited brief. Record independent misses and owner usefulness.
   Broader coverage, paid operation and Telegram delivery have separate gates.
   Price outcomes and any saving in analyst time or tokens remain unmeasured.
