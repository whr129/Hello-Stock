-- Past 24 hours. Public-source counts and sanitized incidents, excluding chat runs.
\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '10s';
SELECT now() AS measured_at;

WITH public_sources AS (
    SELECT id, last_success_at, CASE WHEN poll_health IS NULL
      THEN coalesce(last_error, config->>'alert_last_error')
      ELSE poll_health->>'error' END AS last_error, CASE
        WHEN provider = 'issuer_rss' THEN 'issuer'
        WHEN provider = 'gdelt_gal' THEN 'discovery'
        WHEN config->>'research_review_kind' IN ('fed_policy','bls_cpi','bls_jobs') THEN 'macro'
        ELSE 'other public' END AS kind
    FROM sources WHERE enabled AND owner_user_id IS NULL
)
SELECT s.kind, count(DISTINCT s.id) AS sources,
       count(DISTINCT s.id) FILTER (WHERE s.last_success_at BETWEEN now()-interval '2 hours'
                                    AND now()) AS fresh_2h,
       count(DISTINCT s.id) FILTER (WHERE s.last_error <> '') AS errors,
       count(o.id) AS observations, count(o.id) FILTER (WHERE o.revision > 1) AS revisions,
       count(o.id) FILTER (WHERE o.published_at IS NULL) AS missing_time,
       count(o.id) FILTER (WHERE o.published_at IS NULL
           AND o.metadata_json->>'publication_time_precision' = 'date') AS date_only,
       count(o.id) FILTER (WHERE o.published_at > o.observed_at) AS future_time,
       count(o.id) FILTER (WHERE o.embedding IS NOT NULL) AS vectors,
       percentile_cont(ARRAY[0.5,0.95]) WITHIN GROUP
           (ORDER BY extract(epoch FROM o.observed_at-o.published_at)/60)
           FILTER (WHERE o.revision = 1 AND o.published_at <= o.observed_at) AS capture_minutes
FROM public_sources s LEFT JOIN market_observations o
    ON o.source_id = s.id AND o.public AND o.observed_at BETWEEN now()-interval '1 day' AND now()
    AND o.metadata_json->>'historical_partial' IS DISTINCT FROM 'true'
GROUP BY s.kind ORDER BY s.kind;

WITH scope AS (
    SELECT cursor->>'scope_id' AS id,
           (SELECT jsonb_array_length(members) FROM company_registry ORDER BY id DESC LIMIT 1)
               AS companies
    FROM source_cursors WHERE source_identity = 'gdelt:discovery'
), leads AS (
    SELECT o.id, o.origin, lower(trim(o.title)) AS headline, o.metadata_json->'tickers' AS tickers,
           extract(epoch FROM o.observed_at-(o.metadata_json->>'feed_time')::timestamptz)/60 AS lag
    FROM market_observations o JOIN sources s ON s.id = o.source_id
    WHERE o.public AND s.enabled AND s.owner_user_id IS NULL AND s.provider = 'gdelt_gal'
      AND o.metadata_json->>'scope_id' = (SELECT id FROM scope)
      AND o.observed_at BETWEEN now()-interval '1 day' AND now()
)
SELECT (SELECT companies FROM scope) AS companies,
       (SELECT count(DISTINCT ticker) FROM leads
        CROSS JOIN LATERAL jsonb_array_elements_text(tickers) t(ticker)) AS mentioned,
       count(*) AS leads, count(DISTINCT origin) AS origins, count(DISTINCT headline) AS titles,
       percentile_cont(ARRAY[0.5,0.95]) WITHIN GROUP (ORDER BY lag) AS feed_minutes_per_lead
FROM leads;

SELECT workflow, status, count(*) AS runs,
       percentile_cont(ARRAY[0.5,0.95]) WITHIN GROUP
           (ORDER BY extract(epoch FROM completed_at-started_at)*1000) AS elapsed_ms
FROM runtime_runs
WHERE trigger = 'scheduler' AND started_at BETWEEN now()-interval '1 day' AND now()
  AND workflow IN ('market_alert_assess','market_alert_deliver','market_alert_collect',
                   'issuer_releases', 'issuer_collection','headline_discovery','headline_review')
GROUP BY workflow,status ORDER BY workflow,status;

-- One partially successful cycle can contain several failed requests.
SELECT count(*) AS cycles,
       count(*) FILTER (WHERE status='completed_with_errors') AS partial_cycles,
       sum((regexp_match(summary, '''sources'': ([0-9]{1,9})[,}]'))[1]::bigint)
           AS reported_source_attempts,
       sum((regexp_match(summary, '''failed'': ([0-9]{1,9})[,}]'))[1]::bigint)
           AS reported_source_failures,
       max(completed_at) FILTER (WHERE status='completed'
           AND (regexp_match(summary, '''sources'': ([0-9]{1,9})[,}]'))[1]::bigint > 0
           AND (regexp_match(summary, '''failed'': ([0-9]{1,9})[,}]'))[1]::bigint = 0)
           AS last_successful_poll
FROM runtime_runs WHERE workflow='market_alert_collect' AND trigger='scheduler'
  AND started_at BETWEEN now()-interval '1 day' AND now();

-- Current status remains separate from the rolling totals above.
SELECT count(*) AS active_sources,
       count(*) FILTER (WHERE poll_health->>'error' IS NOT NULL
           OR (poll_health IS NULL
               AND (last_error IS NOT NULL OR config->>'alert_last_error' IS NOT NULL)))
           AS current_errors,
       count(*) FILTER (WHERE poll_health->>'error' IS NOT NULL
           AND (poll_health->>'retry_at')::timestamptz > now()) AS cooldown_sources,
       count(*) FILTER (WHERE poll_health->>'error' IS NOT NULL
           AND poll_health->>'review'='true') AS review_required
FROM sources WHERE enabled AND owner_user_id IS NULL;

-- Each source retains at most 32 incident events. Totals come from poll counters.
-- Only structured status fields are printed, including disabled sources after quarantine.
SELECT s.id AS source_id, s.enabled,
       (event->>'at')::timestamptz AS occurred_at,
       CASE WHEN event->>'stage' IN ('fast','bulk','issuer','discovery')
            THEN event->>'stage' END AS stage,
       CASE WHEN event->>'error' IS NULL THEN 'recovered'
            WHEN event->>'error' ~ '^http_[1-5][0-9]{2}$'
              OR event->>'error' IN ('timeout','network','invalid_feed','provider_failed',
                  'capture_failed','no_evidence','incomplete_evidence')
            THEN event->>'error' ELSE 'provider_failed' END AS status,
       (event->>'duration_ms')::bigint AS duration_ms,
       (event->>'retry_at')::timestamptz AS next_attempt_at
FROM sources s CROSS JOIN LATERAL jsonb_array_elements(s.poll_health->'events') event
WHERE s.owner_user_id IS NULL
  AND (event->>'at')::timestamptz BETWEEN now()-interval '1 day' AND now()
ORDER BY occurred_at DESC, source_id;
ROLLBACK;
