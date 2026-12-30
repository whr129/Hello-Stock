-- Run in a fresh psql -X -v ON_ERROR_STOP=1 session with a read-only role.
-- This measures observed arrivals only. It cannot count releases we never saw.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '10s';
SET LOCAL lock_timeout = '2s';
SET LOCAL TIME ZONE 'UTC';

-- Keep this fixed list in sync with v2.feed_catalog.ISSUER_FEEDS.
WITH roster(ticker, issuer, feed) AS (
    VALUES
        ('AMD','sec-cik-0000002488','https://ir.amd.com/news-events/press-releases/rss'),
        ('INTC','sec-cik-0000050863','https://www.intc.com/news-events/press-releases/rss'),
        ('INTU','sec-cik-0000896878','https://investors.intuit.com/news-events/press-releases/rss'),
        ('KLAC','sec-cik-0000319201','https://ir.kla.com/news-events/press-releases/rss'),
        ('MCHP','sec-cik-0000827054','https://ir.microchip.com/news-events/press-releases/rss'),
        ('MRVL','sec-cik-0001835632','https://investor.marvell.com/news-events/press-releases/rss'),
        ('TER','sec-cik-0000097210','https://investors.teradyne.com/news-events/press-releases/rss'),
        ('EQIX','sec-cik-0001101239','https://investor.equinix.com/news-events/press-releases/rss'),
        ('IDXX','sec-cik-0000874716','https://ir.idexx.com/news-events/press-releases/rss'),
        ('ODFL','sec-cik-0000878927','https://ir.odfl.com/news-events/press-releases/rss'),
        ('PAYX','sec-cik-0000723531','https://investor.paychex.com/news-events/press-releases/rss'),
        ('NVDA','sec-cik-0001045810','https://nvidianews.nvidia.com/cats/press_release.xml'),
        ('TSLA','sec-cik-0001318605','https://ir.tesla.com/rss.xml'),
        ('AXON','sec-cik-0001069183','https://investor.axon.com/press-releases?pagetemplate=rss'),
        ('CSCO','sec-cik-0000858877','https://newsroom.cisco.com/c/services/i/servlets/newsroom/rssfeed.json?feed=press-releases'),
        ('CSX','sec-cik-0000277948','https://csx.com/media/press-releases.rss'),
        ('INSM','sec-cik-0001104506','https://investor.insmed.com/releases?pagetemplate=rss'),
        ('MSFT','sec-cik-0000789019','https://news.microsoft.com/source/tag/press-releases/feed/'),
        ('SNPS','sec-cik-0000883241','https://news.synopsys.com/home?pagetemplate=rss'),
        ('WDAY','sec-cik-0001327811','https://newsroom.workday.com/press-releases?pagetemplate=rss')
), scoped AS (
    SELECT r.ticker, s.id AS source_id, s.last_success_at, s.created_at AS enrolled_at,
           o.id AS obs_id, o.revision,
           (s.config->>'issuer_pending_pages') ~ '^[1-9][0-9]*$' AS pending,
           -- A partial batch with some items can advance last_success_at.
           CASE WHEN s.poll_health IS NULL
                THEN coalesce(nullif(s.last_error, ''), s.config->>'alert_last_error', '')
                ELSE coalesce(s.poll_health->>'error', '')
           END <> '' AS interrupted,
           o.source_identity = 'source:' || s.id::text
             AND o.origin = split_part(r.feed, '/', 3)
             AND starts_with(o.url, 'https://' || o.origin || '/')
             AND substr(o.url, length('https://' || o.origin) + 1) COLLATE "C" ~ CASE r.ticker
                   WHEN 'NVDA' THEN '^/news/[a-zA-Z0-9-]+/?$'
                   WHEN 'TSLA' THEN '^/press-release/[a-zA-Z0-9-]+/?$'
                   WHEN 'MSFT' THEN '^/source/20[0-9]{2}/[0-9]{2}/[0-9]{2}/[a-z0-9-]+/$'
                   WHEN 'CSCO' THEN '^/c/r/newsroom/en/us/a/y20[0-9]{2}/m(0[1-9]|1[0-2])/[a-z0-9-]+[.]html$'
                   WHEN 'CSX' THEN '^/media/press-releases/[a-z0-9-]+$'
                   WHEN 'AXON' THEN '^/20[0-9]{2}-[0-9]{2}-[0-9]{2}-[a-zA-Z0-9,-]+$'
                   WHEN 'INSM' THEN '^/20[0-9]{2}-[0-9]{2}-[0-9]{2}-[a-zA-Z0-9,-]+$'
                   WHEN 'SNPS' THEN '^/20[0-9]{2}-[0-9]{2}-[0-9]{2}-[a-zA-Z0-9,-]+$'
                   WHEN 'WDAY' THEN '^/20[0-9]{2}-[0-9]{2}-[0-9]{2}-[a-zA-Z0-9,-]+$'
                   ELSE '^/news-events/press-releases/detail/[0-9]+/[a-zA-Z0-9-]+/?$'
                 END
             AND o.provider_key = o.url
             AND o.metadata_json->>'release_id' = o.url
             AND o.metadata_json->>'issuer_id' = r.issuer
             AND o.metadata_json->>'issuer_ticker' = r.ticker
             AND o.metadata_json->>'event_type' = 'issuer_release'
             AND coalesce(o.metadata_json->'discovery_only', 'false') = 'false'::jsonb
             AS in_scope,
           o.metadata_json->'historical_partial' IN ('true'::jsonb, 'false'::jsonb)
             AND o.metadata_json->'partial_history' IN ('true'::jsonb, 'false'::jsonb)
             AND coalesce(o.metadata_json->'backfill', 'false') = 'false'::jsonb
             AND coalesce(o.metadata_json->'publication_time_recovered', 'false') = 'false'::jsonb
             AND coalesce(o.metadata_json->>'publication_time_precision', 'instant') = 'instant'
             AND s.created_at IS NOT NULL
             AND o.published_at IS NOT NULL AND o.published_at <= o.observed_at AS valid_clock,
           o.metadata_json->'historical_partial' = 'true'::jsonb
             OR o.metadata_json->'partial_history' = 'true'::jsonb
             OR o.published_at < s.created_at OR o.observed_at < s.created_at AS archived,
           extract(epoch FROM (o.observed_at - o.published_at)) / 60.0 AS lag_min
    FROM roster r
    LEFT JOIN sources s ON s.provider = 'issuer_rss' AND s.enabled AND s.owner_user_id IS NULL
      AND s.url = r.feed AND s.external_account = r.feed
      AND (NOT (s.config ? 'feed_url') OR s.config->>'feed_url' = r.feed)
      AND s.config->>'issuer_id' = r.issuer AND s.config->>'issuer_ticker' = r.ticker
      AND s.config @> '{"pipeline_tier":"v2_issuer","research_review_kind":"issuer_release",
                        "research_enabled":true,"alert_enabled":false}'
    LEFT JOIN market_observations o ON o.source_id = s.id AND o.public
      AND o.observed_at BETWEEN now() - interval '30 days' AND now()
), arrivals AS (
    SELECT *, in_scope AND valid_clock AND NOT archived AND revision = 1 AS original
    FROM scoped
)
SELECT now() AS measured_utc, coalesce(ticker,'TOTAL') AS issuer,
       count(DISTINCT source_id) AS configured,
       count(DISTINCT source_id) FILTER (
           WHERE last_success_at BETWEEN now() - interval '2 hours' AND now()
       ) AS recent_poll,
       count(DISTINCT source_id) FILTER (WHERE interrupted) AS latest_poll_error,
       count(DISTINCT source_id) FILTER (WHERE pending) AS pending_sweeps,
       count(obs_id) AS public_observations,
       count(obs_id) FILTER (WHERE in_scope IS NOT TRUE) AS excluded_identity,
       count(obs_id) FILTER (WHERE in_scope AND valid_clock IS NOT TRUE) AS excluded_clock_or_import,
       count(obs_id) FILTER (WHERE in_scope AND valid_clock AND archived)
         AS excluded_archive_or_pre_enrollment,
       count(*) FILTER (WHERE original) AS originals,
       count(*) FILTER (WHERE in_scope AND valid_clock AND NOT archived AND revision > 1) AS revisions,
       count(*) FILTER (WHERE original AND lag_min <= 30) AS within_30m,
       (count(*) FILTER (WHERE original AND lag_min <= 30))::numeric
         / nullif(count(*) FILTER (WHERE original), 0) AS within_30m_fraction,
       round((percentile_cont(0.5) WITHIN GROUP (ORDER BY lag_min)
              FILTER (WHERE original))::numeric, 1) AS median_minutes,
       round(percentile_disc(0.95) WITHIN GROUP (ORDER BY lag_min)
             FILTER (WHERE original), 1) AS p95_minutes
FROM arrivals GROUP BY GROUPING SETS ((ticker),()) ORDER BY grouping(ticker), ticker;
ROLLBACK;
