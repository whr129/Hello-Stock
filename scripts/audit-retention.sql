-- Count candidates only. Run with psql -X -f scripts/audit-retention.sql.
\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '10s';

SELECT now() AS as_of, pg_database_size(current_database()) AS database_bytes;
SELECT relname, pg_total_relation_size(relid) AS total_bytes,
       pg_indexes_size(relid) AS index_bytes
FROM pg_stat_user_tables ORDER BY total_bytes DESC LIMIT 10;

-- Restrict to successful poll counters. Keep linked traces, action results, errors,
-- chat activity and all unknown summary formats out of the candidate pool.
WITH buckets AS (
    SELECT floor(extract(epoch FROM (now() - r.completed_at)) / 86400) AS age_days,
           count(*) AS n,
           count(*) FILTER (WHERE r.summary IN ('0', '{''evidence'': 0}')) AS empty
    FROM runtime_runs r
    WHERE r.trigger = 'scheduler' AND r.status = 'completed'
      AND r.completed_at IS NOT NULL AND r.started_at <= r.completed_at
      AND r.chat_id IS NULL AND r.telegram_user_id IS NULL AND r.metadata = '{}'::jsonb
      AND ((r.workflow = 'market_alert_deliver' AND r.summary = '0')
        OR (r.workflow = 'market_alert_assess' AND r.summary ~ '^\{''evidence'': [0-9]{1,9}\}$'))
      AND NOT EXISTS (SELECT FROM runtime_steps WHERE run_id = r.id)
      AND NOT EXISTS (SELECT FROM runtime_alerts WHERE run_id = r.id)
      AND NOT EXISTS (SELECT FROM runtime_errors WHERE run_id = r.id)
    GROUP BY 1
), totals AS (SELECT count(*) AS total FROM runtime_runs)
SELECT days, total AS runs, coalesce(sum(empty), 0) AS zero_only_candidates,
       coalesce(sum(n), 0) AS counter_only_candidates,
       total - coalesce(sum(n), 0) AS kept,
       round(100 * coalesce(sum(n), 0) / nullif(total, 0), 2) AS pct_of_runs
FROM (VALUES (1),(3),(7),(14),(30)) AS windows(days)
CROSS JOIN totals LEFT JOIN buckets ON age_days >= days GROUP BY days, total ORDER BY days;

SELECT count(*) AS discovery_leads, min(observed_at)::date AS oldest_day,
       count(*) FILTER (WHERE observed_at < now() - interval '7 days') AS over_7d,
       count(*) FILTER (WHERE observed_at < now() - interval '14 days') AS over_14d,
       count(*) FILTER (WHERE observed_at < now() - interval '30 days') AS over_30d
FROM market_observations o JOIN sources s ON s.id = o.source_id
WHERE o.public AND s.owner_user_id IS NULL AND NOT o.eligible
  AND o.metadata_json @> '{"discovery_only":true}' AND o.article_id IS NULL
  AND NOT EXISTS (SELECT FROM event_evidence WHERE observation_id = o.id);

SELECT count(*) AS signal_snapshots,
       count(*) FILTER (WHERE created_at < now() - interval '30 days') AS over_30d
FROM market_signal_snapshots;
ROLLBACK;
