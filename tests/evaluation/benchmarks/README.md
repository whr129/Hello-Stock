# News benchmarks

These four datasets support offline checks in a clean checkout.

| File | Cases | Purpose |
|---|---:|---|
| [headlines.csv](headlines.csv) | 518 | Paired votes, routing and four recorded prompt scores |
| [fresh.csv](fresh.csv) | 311 | Date eligibility, refusals and distinct story coverage |
| [multiday.csv](multiday.csv) | 1,118 | Ten-day selection, attribution and cost replay |
| [articles.csv](articles.csv) | 64 | Six cohorts of public CMA releases with body hashes, expected actions, companies and citations |

Keep scores and token counts needed by the replay. Write new raw runs under
`data/evaluations/<run>/` and summaries under `reports/eval/`. Run from the repository root.

```sh
PYTHONPATH=src .venv/bin/python tests/evaluation/importance_comparison.py
PYTHONPATH=src .venv/bin/python tests/evaluation/importance_probe.py score tests/evaluation/benchmarks/headlines.csv
```

The [original exports](https://github.com/whr129/Hello-Stock/tree/ae969aa4698a72746e6797959a77638735875e9a/reports/eval)
are available in Git history. To check the December 2026 receipts in a fresh clone with
that commit available, restore them locally and run the optional audit.

```sh
mkdir -p data/evaluations
git archive ae969aa4698a72746e6797959a77638735875e9a 'reports/eval/*.csv' | tar -xf - -C data/evaluations --strip-components=2
.venv/bin/python tests/evaluation/audit_receipts.py
```

Article references contain public sector information licensed under the
[Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).
