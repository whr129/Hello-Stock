# Research data and roster

[Architecture](architecture.md) · [Collection](v2-capture.md) · [Evaluation](v2-replay.md)

## Coverage policy

| Scope | Companies | Purpose |
| --- | ---: | --- |
| Headline collection | 100 | Screen Nasdaq company names and marked tickers locally. Record leads only. |
| Direct releases | 20 of the 100 | Collect announcements from the publishing company. |
| Urgent alert review | 9 of the 20 | Assess eligible releases under the existing budget. |

The custom list uses US incorporation, operating status, normal Nasdaq listings
and distinct issuer IDs. It includes all 20 feed owners. It is neither
the Nasdaq-100 index nor a market-cap ranking. Reviewed issuer coverage is tracked separately from headline matches. Evaluation
samples do not create a production membership group.

Use the issuer's release for what the company announced. Keep separate reporting
for context, verification and leads outside direct coverage. A discovery
headline cannot stand in for a missing official release or mark a company covered.

## Cleaning and duplicate handling

| Step | Rule |
| --- | --- |
| Clean | Strip HTML, hidden text, control characters and extra spaces. Keep numeric signs, units and dates. Remove tracking parameters from ordinary news links, retaining the original link. Official release checks use their own URL rules. |
| Resolve one feed item | Match the source's item ID or canonical URL before applying item limits. Select the newest reliably dated revision. If conflicting versions tie or lack reliable dates, keep unrelated items and flag the poll as incomplete. An old RSS replay cannot displace a known correction. |
| Find exact copies | Match normalized headline **and** body. Keep each publisher's receipt and original evidence link. |
| Group likely rewrites | Within 36 hours, shortlist similar stories and check the claims. Group high-confidence matches for display. Keep conflicting figures, periods, revisions and withdrawals separate. |

The [capture rules](v2-capture.md#discovery-and-search) keep GDELT leads and
opted-in RSS stories separate. A headline group grants no verified event,
issuer vote, alert eligibility or permission to fetch an article. Grouping
uses local processing and any existing eligible vectors.

## Company registry

The latest `company_registry` row is the collection list. Each change adds one
dated version of up to 149 identities. At this size, loading one validated list
keeps an edit atomic and preserves earlier membership for dated lookups.
The headline cursor holds only progress and a fingerprint. Industry or keyword
edits preserve that fingerprint and existing lead links.

A company has a stable issuer ID, ticker, legal name, ticker aliases, news
names, industry and keyword hints. Only an issuer ID and matching symbol in
the [official catalog](../src/news_agent/v2/feed_catalog.py) associate a feed.
Collection still checks the actual feed, release URL and publication time.
An official item can link only to its owner. An incidental name or keyword
cannot grant verified coverage, approval or permission to send data to a model.

Use `/registry` for counts, `/registry NVDA` for one record or `/registry HBM`
for a keyword lookup. Industry and keyword labels are editable editorial tags.
The stored list remains independent of alert eligibility and paid research.

### Historical ranking importer

The original top-500 importer remains available for archived research and offline
replay. It does not start scheduled scoring or report publication. It requires dated
total issuer equity values in USD. Corporate domicile requires documented evidence.
A US listing or a screener country field alone does not establish domicile.
Exclude foreign issuers and depositary receipts with unverified domicile. Represent
one issuer once, with a primary ticker and reviewed share-class aliases.

Rank all issuers on one valuation date. The review rejects mixed dates even if
each row agrees with its own evidence record. The selection requires a
sufficiently complete eligible exchange population.
A valid 500-row file cannot establish that the largest companies were selected.
Do not sum share-class values unless the valuation source defines that treatment.
Review classifications and companies near the cutoff before activation.

```mermaid
flowchart LR
    Sources[Listing, domicile, valuation and industry evidence] --> Candidate[Candidate roster]
    Candidate --> Review[Record reviewer and evidence manifest]
    Review --> Check[Offline contract and consistency checks]
    Check --> Import[Transactional import]
    Import --> Active[One active dated version]
    Active --> Capture[Historical ranking replay]
```

## Storage

| Responsibility | Tables |
| --- | --- |
| Current company identities and historical list versions | `company_registry` |
| Reviewed research coverage | `discovery_rosters`, `discovery_roster_members`, `discovery_source_policies`, `discovery_coverage_intervals` |
| Historical V2 membership | `universe_versions`, `universe_members` |
| Retained evidence and collection progress | `market_observations`, `source_cursors` |
| Event identity and attribution | `event_revisions`, `event_evidence`, `event_issuers` |
| Research assessment and spending | `event_assessments`, `research_budgets` |
| Versioned topics and company exposure | `themes`, `theme_companies`, `theme_events`, `theme_snapshots` |
| Archived completed research | `projection_runs`, `run_items` |

Migration `0022_retire_focused_roster` timestamps retirement of the active V2
subset. Reads before that cutoff retain membership. Later capture cannot inherit
those links from the retired roster. See the [rollout and rollback checklist](discovery-migration.md#remove-the-separate-evaluation-roster).

Migration `0008_versioned_research` adds the original V2 tables. Migration `0009_alert_feedback`
adds private feedback. Migration `0010_source_articles` scopes article URLs to a source
and marks legacy rows unverified. Re-poll the configured sources before evaluating
coverage. Old snapshots remain historical artifacts and may need independent review.
Migration `0011_schema_integrity` enforces required timestamps and parent IDs for
embeddings and removes the duplicate memory ID index. Both migrations retain
per-source articles and their references. Copies are discounted when weighing
evidence, so a future correction can still be traced to its publisher.
Migration `0012_poll_retention` adds the `runtime_runs.started_at` BRIN index
and the `runtime_poll_hours` counters. The [retention runbook](ci-cd.md#routine-poll-retention)
describes compaction, exclusions and recovery.
Migration `0013_source_poll_health` adds a nullable JSONB column to `sources`
for [current cooldowns and up to 32 failure or recovery events](collection-reliability.md).
It does not backfill incidents or modify published evidence.
See the [upgrade and rollback limits](ci-cd.md#failure-and-application-only-rollback).
The application preserves revisions and completed snapshots. SQL constraints enforce
identity and references; the privileged application role can still modify records.
MCP uses a separate read-only role.

## Historical import contract

The exact validators are in [universe.py](../src/news_agent/v2/universe.py).

| Object | Required fields and rules |
| --- | --- |
| Roster | `list_version`, timezone-aware `effective_at`, `source`, `currency=USD`, `members` with at least 500 eligible issuers. |
| Member | `issuer_id`, `ticker`, `name`, `industry`, positive `market_cap`, `valuation_date`, `exchange=NASDAQ`, `security_type=operating_company`; optional `aliases` |
| Identity | Unique issuers and unambiguous primary/alias ticker ownership |
| Selection | Historical ranking selects the first 500 by value, breaking ties by issuer ID. |
| Dates | Valuation date no later than effective date; activation no earlier than availability |

## Evidence review

[roster_review.py](../src/news_agent/v2/roster_review.py) checks the candidate locally.
The manifest binds to the exact input bytes with `candidate_sha256` and records
`reviewer`, timezone-aware `reviewed_at`, `foreign_issuer_policy=us_domiciled_only`,
`coverage_url`, `coverage_and_exclusions`, and one `evidence` record per input issuer.

Each evidence record contains `issuer_id`, `valuation_date`, `listing_date`,
`valuation_basis=issuer_total_usd`, `domicile_country=US`, `operating_company=true`,
and HTTPS `valuation_url`, `listing_url`, `domicile_url`, `classification_url`.
Aliases also require `share_class_url`. Listing evidence must cover the effective
date. The review covers every supplied issuer, including those below the cutoff.

Use documented issuer-wide values. Estimated common-equity values are no longer
accepted by this importer. Record automated review explicitly. Importing a roster
does not authorize delivery.

The command checks consistency and recorded review completeness. It does not fetch
or independently verify the referenced documents. Missing evidence, changed input,
future review dates, provisional fields and conflicting identities block export.
The activation command rechecks the manifest against the original input bytes.
Retain the reviewed input and manifest privately. A reserialized export needs a new manifest.

```bash
python -m news_agent.v2.roster_review candidate.json
python -m news_agent.v2.roster_review candidate.json --review review.json
python -m news_agent.v2.universe candidate.json
python -m news_agent.v2.universe candidate.json --review review.json --apply --activate --seed-themes
```

Review output uses exclusive creation. The default universe command previews offline.
`--previous prior-roster.json` compares local versions. `--apply` writes atomically;
`--activate` selects one version under a transaction lock. Identical reimports add
nothing. Changed content under an existing version, future activation, older
replacement and reactivation of a retired version are rejected.

Historical attribution uses the version effective, imported and activated by the
cutoff. A roster change does not enable quote collection for all members.
`--seed-themes` creates candidate definitions only, without exposure links or model calls.

## Decisions and limits

| Decision | Benefit | Cost or limit |
| --- | --- | --- |
| Stable issuer identity | Avoids duplicate companies across share classes | Requires reviewed aliases and valuation treatment |
| Dated membership | Supports reproducible historical attribution | Missing old membership remains unavailable |
| Human evidence review | Makes domicile and valuation assumptions explicit | Completeness checks cannot prove source accuracy |
| Additive schema | Preserves shared data and delivery checkpoints | Legacy shared tables remain until their callers are retired |

Unit and PostgreSQL tests cover validation, review gates, activation, repeated imports
and as-of membership. Tests do not certify the economic accuracy of a live roster.

## Company source checks

Run `python -m news_agent.v2.feed_catalog` from the collector network. Add
`--candidate FILE` to check the ticker and issuer ID of each owner locally.
The probe reads public feeds without database access, model calls or delivery.
No requests send roster data to providers.

| Source | Check | Limit |
| --- | --- | --- |
| [Nasdaq Trader](https://nasdaqtrader.com/Trader.aspx?id=TradeHaltRSS) | Nasdaq venue, symbol, reason and Eastern halt time | A halt can have multiple causes. |
| [NVIDIA](https://investor.nvidia.com/investor-resources/rss/default.aspx) and [Tesla](https://ir.tesla.com/press?view=all) | First-party link, publication time and distinct text | Some releases promote products or announce webcasts. |
| [AMD](https://ir.amd.com/news-events/press-releases), [Intel](https://www.intc.com/sitemap), [Intuit](https://investors.intuit.com/sitemap), [KLA](https://ir.kla.com/news-events/press-releases), [Microchip](https://www.microchip.com/en-us/about/media-center/rss-feeds), [Marvell](https://investor.marvell.com/sitemap) and [Teradyne](https://investors.teradyne.com/sitemap) | Add `--pages` to check one dated release when a feed lacks text. Allow only fixed HTTPS hosts and release paths. Reject redirects. | A description or article paragraph confirms text availability on one page. |
| [Apple](https://www.apple.com/newsroom/rss-feed.rss) | Distinguish update from publication time | Date-only records cannot support intraday replay. |
| [GDELT Article List](https://blog.gdeltproject.org/announcing-the-gdelt-article-list-rss-feed/) | Add `--headlines` with a candidate. Count distinct HTTPS links per issuer from a rolling feed. | Time can mean first observation. Mentions are discovery leads only. |

Use the [company registry](#company-registry) JSON as the probe input. The scan accepts explicit cashtags,
Nasdaq-prefixed symbols and unique name phrases. It never opens links from GDELT.
Review the feed timestamp and avoid adding counts across overlapping windows.

Measure issuers checked, issuers mentioned and verified primary coverage separately.
An empty window cannot prove the absence of news. Neither source checks nor
headline matches authorize model scoring or establish complete issuer coverage.

## Headline collection

Migration `0023` preserves your existing list. On a fresh database, the bot or
capture scheduler automatically installs the [bundled 100 companies](../src/news_agent/v2/companies.json)
once. Check the list with `/registry`. Startup makes no feed or model requests.
With `CHANGE_CAPTURE_ENABLED=true`, the first scheduled headline poll sets up
GDELT collection. A disabled or conflicting source stays blocked. If saved
progress points to a missing or different list, collection stops for review.

For an optional manual override, use a complete JSON file in the same `members` format.
`issuer_id`, `ticker` and `name` are required. `aliases`, `news_names`, `industry`
and `keywords` are optional. Duplicate issuers and ambiguous identifiers fail
validation. The command replaces the active list in one transaction.

```bash
python -m news_agent.v2.headlines --configure collection.json
python -m news_agent.v2.health
```

The scheduler samples one public GDELT feed about every 15 minutes. No company
list leaves the host. Save each distinct matching URL in the bounded feed with
title, candidate tickers, observation time and a scope fingerprint. Ignore
repeated windows and feeds over 30 minutes old. The [reading queue](v2-capture.md#headline-reading-queue)
uses local rules until the separate Decisions worker is authorized. The
[article reader](v2-capture.md#selective-article-reading) requires its own publisher
permissions. Its results stay private and cannot trigger alerts. The owner can
[request unverified links](telegram-upgrade.md#five-minute-check) in Telegram.

**Future source improvement.** Review frequent leads outside direct coverage
to find missing issuer feeds. Check provenance, publication times and duplication
before promoting any new source. Keep headline hits out of alert decisions.

Compare `headline_discovery.companies` and `mentioned_24h` with the issuer feed
counts and verified discovery coverage separately. An hour without
a current discovery window raises a health warning. Sampling misses stories,
and several links can repeat one story. [Benchmark](../reports/hello-stock-architecture.html#evaluation).

### Financial news RSS

Alongside CNBC and Nasdaq, the [source list](market-research/default-sources.json)
includes Investor’s Business Daily, MarketWatch, [CBS MoneyWatch](https://www.cbsnews.com/rss/),
TheStreet, [The Guardian](https://www.theguardian.com/help/feeds),
[TechCrunch](https://techcrunch.com/rss-terms-of-use/) and Semiconductor Engineering.
Every 30 minutes the collector checks up to 25 items per new feed from the past
72 hours. It keeps the publisher and original link for discovery. Linked articles
may require a subscription. These feeds cannot confirm an issuer announcement
or trigger paid alert review.

## Direct issuer collection

Preview the fixed URLs with `python -m news_agent.v2.issuer_feeds`. For one
manual poll use `--apply --limit 3`. Repeat `--ticker` to select specific feeds.
The scheduler requires both `CHANGE_CAPTURE_ENABLED=true` and
`ISSUER_FEEDS_ENABLED=true`. It runs two independent collection jobs. Each poll
examines up to 200 RSS entries and fetches up to three detail pages per feed.

| Job | Companies | Interval |
| --- | --- | --- |
| `issuer_releases` | AMD, INTC, INTU, KLAC, MCHP, MRVL, NVDA, TER, TSLA | 5 minutes with alerts enabled, otherwise 15 |
| `issuer_collection` | AXON, CSCO, CSX, EQIX, IDXX, INSM, MSFT, ODFL, PAYX, SNPS, WDAY | 15 minutes |

The [feed checks](#free-official-feed-checks) list the original sources.
No separate database or API key is required. A successful poll can
return old releases. See [rolling coverage](collection-reliability.md#bounded-issuer-catch-up).

| Check | Result |
| --- | --- |
| Fixed issuer host, original release path, publication time with zone and usable text | Keep a public observation with a stable source and revision. Reject redirects. |
| Older than 72 hours at first collection | Retain for historical reference only. |
| Issuer ID and ticker or alias match the roster at publication and collection | Link the event only to the source owner. Later activation cannot backdate a match. |
| Missing date, missing excerpt or partial page fetch | Skip invalid items. Inspect errors and processed counts in the scheduler trace. |

Only eligible releases from the original nine enter the alert article store.
The other 11 write dated evidence and corrections without triggering alert
assessment. The alert service checks urgency separately. Its default 30-minute window is
shorter than the 72-hour research window. The collector cannot send a message.
Dedicated sources stay outside manual refresh and fast RSS polling. Turning the issuer
switch off stops scheduled collection and preserves public evidence. Apple stays
outside this set because update times alone do not establish publication.

## Free official feed checks

On 30 December 2026, we screened candidate public endpoints for the 91 companies
without feeds and rechecked the original nine. The VPS could read dated RSS
entries from all 20 selected hosts without a subscription or API key.
The 11 additions also passed 14 sampled release-page checks from that network.
The table counts entries parsed from one public sample per added feed, including
archived releases. It measures availability at the time of the check.

| Issuer | Entries | Text source |
| --- | ---: | --- |
| [Axon](https://investor.axon.com/press-releases) | 5 | Release description |
| [Cisco](https://newsroom.cisco.com/c/r/newsroom/en/us/rss-feeds.html) | 20 | RSS summary or opening paragraph for title-only entries |
| [CSX](https://www.csx.com/media/press-releases) | 10 | RSS summary |
| [Equinix](https://investor.equinix.com/news-events/press-releases) | 6 | Release page |
| [IDEXX](https://ir.idexx.com/news-events/press-releases) | 10 | Release page |
| [Insmed](https://investor.insmed.com/releases) | 5 | Release description |
| [Microsoft](https://news.microsoft.com/source/tag/press-releases/) | 10 | Embedded release HTML |
| [Old Dominion](https://ir.odfl.com/news-events/press-releases) | 10 | Release page |
| [Paychex](https://investor.paychex.com/news-events/press-releases) | 10 | Release page |
| [Synopsys](https://news.synopsys.com/home) | 10 | Release description |
| [Workday](https://newsroom.workday.com/press-releases) | 5 | Release description |

Six isolated PostgreSQL sweeps over the same sample stored 101 observations,
cleared pending pages by sweep five and produced zero alert articles. All 101
predated the test enrollment. Ongoing completeness and time to first capture
need observation after deployment.

**Pending.** [Micron](https://investors.micron.com/news/default.aspx),
[Qualcomm](https://investor.qualcomm.com/news-events/press-releases/default.aspx),
[Costco](https://investor.costco.com/news/default.aspx), Meta and Airbnb returned
public feeds locally. Q4-hosted requests repeatedly hit HTTP 429 from the VPS.
Keep these out of the schedule until access is reliable. Apple supplied only
update times. A failed probe leaves coverage unknown. Model use and delivery
still require separate approval.

## Free valuation checks

Use dated USD share prices from the [ITOT](https://www.ishares.com/us/products/239724/)
and [IWV](https://www.ishares.com/us/products/239714/) holdings files. Save the files
with the review since the download URLs roll forward. Both funds use the same provider.
The funds' position values and quantities do not represent issuer capitalization.

Multiply each listed class price by its respective reported outstanding shares.
Check recent corporate actions, unlisted shares, paired interests and treasury stock
before combining classes. Compare the result with an external screen such as
[TickerAtlas](https://github.com/MeridianAlgo/TickerAtlas). Its update time alone
does not establish a valuation date. A small difference is a diagnostic.
Resolve disputed membership on both sides of the cutoff before activation.
