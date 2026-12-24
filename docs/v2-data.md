# Versioned research data

Migration `0008_versioned_research` adds v2 tables alongside the existing schema.
It leaves current source ingestion, entities, article pruning, signal snapshots,
alert budgets, delivery checkpoints and private memory intact. The migration performs
no backfill, network request, paid assessment or send. Its downgrade removes v2 records.
Use an application rollback against the expanded schema to preserve those records.

The new tables are grouped by responsibility.

| Purpose | Tables |
| --- | --- |
| Dated coverage | `universe_versions`, `universe_members` |
| Retained evidence | `market_observations`, `source_cursors` |
| Event identity and supporting facts | `event_revisions`, `event_evidence`, `event_issuers` |
| Paid assessment bookkeeping | `event_assessments`, `research_budgets` |
| Versioned topic relationships | `themes`, `theme_companies`, `theme_events`, `theme_snapshots` |
| Completed results | `projection_runs`, `run_items` |

Observations retain the source identity, title, permitted excerpt, URL, original
publication time and time first observed. Pruning a legacy article or source clears its
optional foreign key. It preserves the retained v2 provenance. A direct issuer link
must reference evidence attached to that event revision. A run item's assessment must
belong to its event revision. Assessment claims are unique by revision, input digest,
provider, model and prompt version. Research budgets are separate from alert budgets.

Versioned rows are append-only through the v2 services. SQL uniqueness and foreign keys
prevent duplicate claims and mismatched references. The privileged application database
role can still update rows. Read-only MCP roles and publication checks belong to the
subsequent service implementation.

## Import a roster

Provide an approved JSON file with these top-level fields.

```json
{
  "list_version": "nasdaq-2026-12-01",
  "effective_at": "2026-12-01T00:00:00Z",
  "source": "Approved listing and valuation snapshot identifier",
  "currency": "USD",
  "members": [
    {
      "issuer_id": "stable-provider-issuer-id",
      "ticker": "EXM",
      "name": "Example Company",
      "industry": "Semiconductors",
      "market_cap": "1000000000.00",
      "aliases": ["OLD"],
      "valuation_date": "2026-11-30",
      "exchange": "NASDAQ",
      "security_type": "operating_company"
    }
  ]
}
```

This shortened example is illustrative. The importer requires at least 500 unique
eligible issuers. Prepare one issuer per company across share classes, with a primary
ticker and other share classes in `aliases`. Provide reviewed Nasdaq operating companies
with total company values converted to USD. The importer selects the largest 500
and breaks ties by issuer ID. It cannot prove the upstream list contains the
largest companies or verify its economic classifications.

The importer rejects duplicate issuers, overlapping ticker ownership, invalid values,
unknown fields, a missing timezone, and valuations after the effective date. Funds,
units, warrants and other security types fail the operating-company check. Changing the
same version's contents is rejected. Input order and decimal formatting do not alter the
fingerprint. Imports never mark all 500 entities active for quote collection.

Run from the checkout with the project environment installed.

```bash
python -m news_agent.v2.universe roster.json
python -m news_agent.v2.universe roster.json --previous prior-roster.json
python -m news_agent.v2.universe roster.json --apply
python -m news_agent.v2.universe roster.json --apply --activate --seed-themes
```

The default command validates and previews offline. Without `--previous`, all members
appear as additions. With `--apply`, the importer compares against the active database
roster and writes within one transaction. A repeated identical version creates no rows.
Activation uses an advisory transaction lock, rejects future or older membership, and
selects one active version atomically. Once a version has been retired, create a new
version to reintroduce its membership so activation history remains intact.

`members_as_of(session, cutoff)` returns the last version activated by the cutoff, with
both effective and import timestamps no later than that time. It includes prior
activated versions after they leave active service and excludes staged versions. This
prevents today's roster from silently entering historical research.

`--seed-themes` adds existing configured topics as version-1 candidates with aliases.
It creates no company exposure links and does not publish or pay to embed a topic.
Repeated seeding preserves prior definitions. Theme approval, naming and matching belong
to the observation and scoring services.

## Verification

The unit cases cover canonical imports, ticker collisions, partial lists and invalid
values. The opt-in PostgreSQL case verifies atomic activation, repeat imports,
as-of lookup and rejection of conflicting version contents. It uses only the existing
`NEWS_AGENT_TEST_DATABASE_URL` disposable database convention. Existing migration
round-trip tests exercise the new migration when PostgreSQL is available.
