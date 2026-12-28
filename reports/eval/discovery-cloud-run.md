# Discovery cloud implementation record

**In progress · no promotion.** Based on `cbb552c064bc09320566c02d85677d1be633b805`.
Python 3.12.14, isolated PostgreSQL 16 and pgvector, virtual dates, fictional companies,
reviewed local fixtures, no private data or paid API access. No VPS, Telegram or
production operations. PR #53 reference 888 passed, one skip. Own frozen V2
reply replay passed 13/13 with zero calls or sends. Database baseline running.

## Work log

- R0. The legacy scheduler writes projections after scoring. The daily renderer,
  CLI, V2 MCP, Telegram aliases and health read current snapshots. Exact message
  replies use runtime references and pinned revisions. Replay, exports, regression
  and retention require those histories. Urgent alerts use a separate outbox.
  Keep all these paths until a later authenticated cutover.
- R1–R8 pending. Run the [engineering checklist](../../docs/discovery-engineering.md).
- A–E pending. Mandatory unresolved checks include independent archives, rights,
  real decisions, owner ratings, elapsed sessions, market exits, opt-in and recovery.
