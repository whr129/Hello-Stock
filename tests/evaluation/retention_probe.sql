-- Run with psql on an isolated migrated PostgreSQL test database. All rows are synthetic.
\set ON_ERROR_STOP on
BEGIN;
DO $$
BEGIN
    IF current_database() <> 'news_agent_alert_tests' THEN
        RAISE EXCEPTION 'Use the disposable news_agent_alert_tests database';
    END IF;
END $$;

CREATE TEMP TABLE poll_sample (LIKE public.runtime_runs INCLUDING INDEXES);
-- Preserve the pre-0012 baseline when the source table already has a BRIN index.
CREATE FUNCTION pg_temp.drop_sample_brin() RETURNS void LANGUAGE plpgsql AS $$
DECLARE index_name text;
BEGIN
    FOR index_name IN
        SELECT c.relname FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid
        JOIN pg_am a ON a.oid=c.relam
        WHERE i.indrelid='pg_temp.poll_sample'::regclass AND a.amname='brin'
    LOOP
        EXECUTE format('DROP INDEX pg_temp.%I', index_name);
    END LOOP;
END;
$$;
SELECT pg_temp.drop_sample_brin();
INSERT INTO poll_sample
    (id, workflow, trigger, status, summary, metadata, started_at, completed_at)
SELECT i + 1, CASE WHEN i % 2 = 0 THEN 'market_alert_assess' ELSE 'market_alert_deliver' END,
       'scheduler', 'completed',
       CASE WHEN i % 2 = 0 THEN '{''evidence'': ' || (i % 71)::text || '}' ELSE '0' END,
       '{}'::jsonb, ts, ts + interval '1 millisecond' * (5 + i % 250)
FROM generate_series(0, 1036799) i
CROSS JOIN LATERAL (
    SELECT '2026-11-25 00:00:00+00'::timestamptz + (i / 2) * interval '5 seconds' AS ts
) x;
ANALYZE poll_sample;

-- One warm-up and 11 timed executions of the operator health query.
CREATE FUNCTION pg_temp.measure_sample(label text) RETURNS void LANGUAGE plpgsql AS $$
DECLARE
    times double precision[] := '{}';
    started timestamptz;
    stats record;
BEGIN
    FOR i IN 0..11 LOOP
        started := clock_timestamp();
        SELECT count(*) AS runs, count(*) FILTER (WHERE status = 'failed') AS failures,
               count(*) FILTER (WHERE status = 'completed_with_errors') AS partial,
               count(*) FILTER (WHERE status = 'running' AND started_at < '2026-12-24 23:45Z')
                   AS stalled
        INTO stats FROM poll_sample
        WHERE trigger = 'scheduler' AND started_at >= '2026-12-24 00:00Z'
          AND started_at < '2026-12-25 00:00Z';
        IF i > 0 THEN
            times := array_append(times, 1000 * extract(epoch FROM clock_timestamp() - started));
        END IF;
        IF stats.runs <> 34560 OR stats.failures + stats.partial + stats.stalled <> 0 THEN
            RAISE EXCEPTION 'Unexpected 24-hour result';
        END IF;
    END LOOP;
    RAISE NOTICE '%: bytes %, median ms %', label, pg_total_relation_size('poll_sample'),
        (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY elapsed) FROM unnest(times) elapsed);
END;
$$;

SELECT pg_temp.measure_sample('30 days');
CREATE INDEX poll_brin ON poll_sample USING brin (started_at);
SELECT pg_temp.measure_sample('30 days + BRIN');
DROP INDEX pg_temp.poll_brin;
CREATE INDEX poll_btree ON poll_sample (started_at);
SELECT pg_temp.measure_sample('30 days + B-tree');
DROP INDEX pg_temp.poll_btree;
ALTER TABLE pg_temp.poll_sample RENAME TO all_polls;
CREATE TEMP TABLE poll_sample (LIKE public.runtime_runs INCLUDING INDEXES);
SELECT pg_temp.drop_sample_brin();
INSERT INTO poll_sample SELECT * FROM all_polls WHERE started_at >= '2026-12-18 00:00Z' ORDER BY id;
ANALYZE poll_sample;
SELECT pg_temp.measure_sample('7 days');
CREATE INDEX poll_brin ON poll_sample USING brin (started_at);
SELECT pg_temp.measure_sample('7 days + BRIN');
ROLLBACK;
