# Selective article reading and event extraction

31 December 2026 · [Worker setup](../../docs/v2-capture.md#selective-article-reading) · [Benchmark](../../tests/evaluation/benchmarks/articles.csv)

**Keep the reader private and off by default.** The rules can identify directly
stated events with supporting paragraphs. They miss many developments that depend
on several sentences or indirect wording. No paid calls or production article
downloads were activated.

## What the rules found

The local extractor read 64 archived UK Competition and Markets Authority releases.
The replay verified every body hash before scoring. An exact match requires the
reference action, all and only the named parties and an accepted paragraph.
These English releases informed development. They cannot establish performance
on unseen financial journalism.

| Development pass | Exact matches / events emitted | Exact matches / 20 releases naming a registry company |
| --- | ---: | ---: |
| Direct actions with strict ticker casing | 3/9 | 1/20 |
| Preserve proper names and explicit merger counterparties | 5/9 | 2/20 |
| Recognize confirmed investigations and distinguish allegations | 15/19 | 11/20 |
| Require direct regulatory objects and reject incidental agreements | **14/15** | **10/20** |

The final pass abstained on 49/64 releases. It lost one correct match and removed
three incomplete ones. In C08 the refund order named the responsible party but
the result missed a second affected business. Ten candidates included a registry
match. All ten matched the reference. This subset uses name lookup only. Live
reading additionally requires a matching headline hint and publisher policy.

## What was exercised

| Check | Result |
| --- | --- |
| Three live GOV.UK pages | All three passed access, content and date checks. All publication times matched the archive. E07 identified Google and Meta in a probe. B03 and A01 abstained under the final rules. |
| PostgreSQL worker with fictional pages | Concurrent claims produced one fetch. A correction hid the old event. Withdrawal during pacing prevented the page request. Withdrawal during retrieval discarded the body. No verified evidence was created. |
| Model selection with simulated responses | Only an already supported event could move first. Refusal, missing permission, budget exhaustion and unknown charges retained local evidence. Live model quality and costs remain unmeasured. |

Live page checks used the archived publication time plus four hours as a
simulated observation time. They tested retrieval separately from the scheduler.
The [earlier live Decisions experiment](publisher-grounding-20261231.md) used a
different extraction method. Its prices and scores do not describe this worker.

The isolated PostgreSQL suite passed 1,906 tests. The opt-in external source
pack was skipped. Ruff, a migration round trip from `0024` to `0025` and the
Alembic schema check passed.

## Replay

Use the six licensed archives from the [article probe](../../tests/evaluation/article_probe.py).
The command accepts their `bodies.jsonl` files in any order. It rejects missing,
duplicate or changed releases and emits counts without exporting text.

```sh
PYTHONPATH=src .venv/bin/python tests/evaluation/article_events.py data/article-*/bodies.jsonl
```

Before activation, test fresh, permitted articles across publishers and languages.
Measure correct events per selected headline, unmatched companies, duplicate
events, unsupported claims, latency and incremental cost. Keep results out of
verified rankings and alerts.

Contains public sector information from the UK Competition and Markets Authority
licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).
