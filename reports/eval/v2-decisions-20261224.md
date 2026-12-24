# Decisions evaluation · 24 December 2026

**Recommendation** Keep scheduled research at $0 until the roster and issuer
feed pass review. Start the supervised pilot with a $1 monthly cap, separate
from alerts. Revisit the cap using measured usage and cost per useful result.
Keep the current alert thresholds.

| Live request | Synthetic cases | Result | Estimated cost |
| --- | ---: | --- | ---: |
| Alert routing | 24 | 23 correct routes, all 8 urgent detected, no false urgency, 75% sentiment accuracy | $0.0032720 |
| Research materiality | 24 | All 8 urgent cases scored at least 2. All 16 others scored below 2. | $0.0025489 |
| Total | 48 | Same 24 inputs evaluated twice | $0.0058209 |

Mean research scores were 2.646 for urgent, 0.562 for daily and 0.007 for
ignored items. One daily item was routed to ignore. Cost uses recorded token
usage and the configured [Decisions rates](https://developers.openai.com/api/docs/guides/decisions).
Verify actual charges against billing.

The [holdout](../../tests/evaluation/market_alert_openai_holdout_cases.jsonl)
measures routing on balanced synthetic cases. The [research test](../../src/news_agent/evaluation/materiality.py)
uses those labels as a proxy. Neither test establishes real-world prevalence,
issuer coverage, investment returns or Telegram delivery. Use the
[replay protocol](../../docs/v2-replay.md) for the pilot.
