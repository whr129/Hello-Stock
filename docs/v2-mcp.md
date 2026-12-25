# Private completed-research reads

The v2 read service is shared by the CLI, Telegram adapter and a genuine MCP 2.2
Streamable HTTP server. It does not run models, refresh sources, fetch links, send
messages, or modify caches. The server exposes five tools and no administrative
capabilities.

| Tool | Result |
| --- | --- |
| `get_market_changes` | Industry breadth and leading companies, plus attributed events |
| `get_company_timeline` | Company milestones and corrections from retained completed runs |
| `get_event_evidence` | Paginated citations for one exact event ID and revision in a run |
| `get_signal_history` | Saved company or approved-theme snapshots over up to 366 days |
| `get_themes` | Reviewed themes, incomplete growth coverage and separately labeled inferred exposure |

All tools accept `run_id`, `limit` (1–100, default 20), and `offset`. An omitted
run resolves once to the newest completed run. The response returns `run_id`,
`previous_run_id`, `as_of`, roster/scoring versions, source freshness, coverage
and a `next_offset`. Subsequent pages require that run ID. Never substitute a
new run for a missing pinned run. A missing or revoked snapshot returns
`status: unavailable`, without revealing inaccessible IDs.

Changes `items` contain industry objects with at most three leading companies.
The separate `events` array contains at most 100 related events, with an explicit
truncation flag. Each event has at most three citation excerpts; use its event ID
and revision with `get_event_evidence` to page all citations. Excerpts are bounded
to 2,000 characters and titles to 512. Missing URLs remain null; stored URLs are
`unverified`, never assumed reachable. Article text is marked untrusted data.
Event materiality is informational, not a trade recommendation.

Timeline accepts an issuer ID or dated ticker/alias and optional start/end dates.
It scans retained completed runs with cutoffs no later than the pinned cutoff and
completion times no later than the pinned completion. It deduplicates revision
IDs, keeps the latest permitted frozen copy, and orders milestones by observation
time. Every item includes its source `run_id` for evidence follow-ups. The scan is
bounded to 128 runs and 366 days before the pin, with explicit truncation or
unavailable-history gaps. Pagination applies after ordering and deduplication.
`retained_completed_runs_only` distinguishes this history from unpublished or
missing observations. Internal adapters may also filter by event ID. Signal history reads
completed snapshots with completion timestamps no later than the pinned run,
orders them by cutoff/ID, and returns explicit incompatible-version or missing
snapshot gaps. Historical scores are never recomputed. History defaults to 30
days and `window=7d` applies to theme snapshots.

Any revoked, missing or uncertain supporting observation withholds the entire
run, including derived industry scores. The service checks each observation is
still public and its current source is global and enabled. Approved theme counts
must carry frozen supporting evidence IDs. Candidates and raw provider payloads,
private conversations, user IDs, assessment request IDs and source identities
are not returned. Internal coverage reasons are reduced to categories. A run
older than 26 hours, missing source success, or failed/stale required feeds is
marked stale. Baseline absence remains an explicit independent gap.

## Planned evidence search

**Design only.** Keep `get_event_evidence(run_id, event_id, revision)` for
a claim already sent in a report. Add `search_evidence` for a new question
about a company or topic before a research run has been published.

| Contract | Proposed behavior |
| --- | --- |
| Input | Require a ticker or text query. Accept a bounded date range, a page size up to 20 and a continuation cursor. |
| Selection | Start with verified public issuer and macro releases. Match the issuer at observation time. Exclude discovery leads, private or disabled sources, recovered dates and historical imports. |
| Ordering | Pin the first request's UTC cutoff and last evidence ID in the cursor. Order by observation time and ID, newest first. Collapse copies and label corrections and withdrawals. |
| Output | Return the event ID, revision, evidence ID, title, bounded excerpt, publisher, original URL when available, published and observed times, coverage gaps and next cursor. Treat all text as untrusted. |
| Access | Grant the reader only a reviewed view of allowed fields. Recheck access on every page and exact lookup. Never expose raw articles, private chat or model inputs. |

Implement the public database view first, then share one read function across MCP,
the CLI and Telegram fallback. Keep the bot's message-to-evidence mapping private.
A reply must resolve the original revision or say it is unavailable. A fresh
search may show a newer revision separately. No web requests, prices, model calls
or writes on either path.

Before release, test a non-pilot issuer, duplicate stories, a correction between
pages, revoked access, a missing reference and identical results through MCP and
the local fallback. Keep the five current tools until historical comparisons
and reply references work independently of scheduled snapshots.

## Database role

Use a dedicated non-owner login. An operator runs the following as an authorized
database administrator against the intended database after migration 0008.
Supply a generated password through the interactive prompt, never in committed
SQL, shell arguments or logs. Adjust the database name to the deployment.

```sql
CREATE ROLE hello_stock_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
\password hello_stock_reader
GRANT CONNECT ON DATABASE news_agent TO hello_stock_reader;
GRANT USAGE ON SCHEMA public TO hello_stock_reader;
GRANT SELECT ON projection_runs TO hello_stock_reader;
GRANT SELECT (list_version, issuer_id, ticker, aliases) ON universe_members TO hello_stock_reader;
GRANT SELECT (id, source_id, public) ON market_observations TO hello_stock_reader;
GRANT SELECT (id, owner_user_id, enabled) ON sources TO hello_stock_reader;
ALTER ROLE hello_stock_reader SET default_transaction_read_only = on;
ALTER ROLE hello_stock_reader SET statement_timeout = '10s';
```

This first implementation uses narrowly granted tables/columns, not the
proposed reviewed database views. The application enforces public-row filtering;
the role can read the frozen projection JSON and permission columns directly.
It cannot read source content, conversations, provider credentials or observation
text. Confirm the deployed database has no broad privileges inherited through
`PUBLIC`; do not grant application-owner membership. Database views or row-level
security remain additional hardening before broader access.

## Runtime and access

Set `V2_MCP_DATABASE_URL` to the dedicated asyncpg reader URL and
`V2_MCP_TOKEN` to the private bot credential. Use at least 32 ASCII characters.
Leave the optional `V2_MCP_CODEX_TOKEN` unset until remote access is approved.
The process does not load application settings.

The standalone listener uses `127.0.0.1:8000/mcp`. For Docker, prepare the
ignored file `.env.mcp` with mode 0600 and only the service variables
above. Use host `postgres` in the reader URL. Put a copy of the bot credential
in the application `.env` as `V2_MCP_TOKEN`. Keep the Codex credential out of
the bot. The optional Compose profile allows the bot to connect to
`http://research-mcp:8000/mcp` and publishes only on VPS loopback.

Provision the reader and start the service once using the approved application
digest. The deployment controller includes a running MCP service in subsequent
promotions and restores the saved service set on rollback.

```bash
docker compose --profile research up -d --no-deps --no-build --pull never research-mcp
```

Keep MCP on the VPS. Configure Tailscale and review network access before
registering a Codex client or testing remote reads.

The server uses SDK DNS-rebinding protection, rejects unapproved Host/Origin
headers and authenticates initialization, discovery and tool calls. It accepts
16 KiB request bodies, limits server concurrency to 20, uses a two-connection
pool, and caps reads at 15 seconds with a 10-second database command timeout.
Only tool name, status, duration and public run ID are logged. Connection details
and database errors are not returned. Updating tokens requires restarting the
service. The CLI does not require an HTTP token because it uses database-role
authentication directly.

The implementation follows the installed SDK's [MCPServer migration guide](https://py.sdk.modelcontextprotocol.io/v2/migration/).
Offline tests cover actual SDK registration and synthetic HTTP initialization,
read-only tool discovery, authentication/origin checks, run pinning, redaction,
revocation, historical ordering, deduplication, scan limits and scoring-version
gaps. An opt-in disposable PostgreSQL test exercises completed-run filtering and
revocation. No live database, network isolation,
Tailscale, Codex connection or deployment has been exercised by these tests.
