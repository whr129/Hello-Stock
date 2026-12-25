-- Operator review only. No model requests, labels, writes or changes to delivery.
\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '10s';

-- Compare the latest 500 eligible observations from the past seven days.
-- A match is a lead to inspect, even when cosine similarity is close to one.
WITH recent AS MATERIALIZED (
    SELECT o.id, o.url, o.published_at, o.observed_at, o.embedding, o.embedding_model,
           o.metadata_json->>'fiscal_period' AS period, e.event_key, e.event_type,
           array_agg(i.issuer_id ORDER BY i.issuer_id) AS issuers
    FROM market_observations o
    JOIN sources s ON s.id = o.source_id
    JOIN event_evidence v ON v.observation_id = o.id AND v.relationship = 'supports'
    JOIN event_revisions e ON e.id = v.event_revision_id
    JOIN event_issuers i ON i.event_revision_id = e.id AND i.observation_id = o.id
    WHERE o.public AND o.eligible AND s.enabled AND s.owner_user_id IS NULL
      AND o.observed_at BETWEEN now() - interval '7 days' AND now()
      AND o.published_at <= now() AND e.known_at <= now() AND e.status = 'active'
      AND i.relationship = 'direct' AND o.embedding_model IS NOT NULL
      AND o.embedding IS NOT NULL AND vector_norm(o.embedding) > 0
      AND (o.metadata_json->>'embedding_at')::timestamptz <= now()
      AND NOT (o.metadata_json @> '{"historical_partial":true}'
               OR o.metadata_json @> '{"discovery_only":true}'
               OR o.metadata_json @> '{"withdrawn":true}')
      AND NOT EXISTS (
          SELECT FROM event_revisions n WHERE n.event_key = e.event_key
            AND n.revision > e.revision AND n.known_at <= now()
      )
      AND NOT EXISTS (
          SELECT FROM market_observations n WHERE n.source_identity = o.source_identity
            AND n.provider_key = o.provider_key AND n.revision > o.revision
            AND n.observed_at <= now()
      )
    GROUP BY o.id, e.id
    ORDER BY o.observed_at DESC, o.id DESC LIMIT 500
)
SELECT a.id AS newer_id, b.id AS earlier_id, a.embedding_model,
       round((1 - b.distance)::numeric, 4) AS cosine
FROM recent a CROSS JOIN LATERAL (
    SELECT r.id, r.embedding <=> a.embedding AS distance
    FROM recent r
    WHERE (r.observed_at, r.id) < (a.observed_at, a.id)
      AND r.issuers = a.issuers AND r.event_type = a.event_type
      AND r.event_key <> a.event_key AND r.url <> a.url
      AND r.embedding_model = a.embedding_model
      AND r.period IS NOT DISTINCT FROM a.period
      AND r.published_at BETWEEN a.published_at - interval '36 hours'
                             AND a.published_at + interval '36 hours'
    ORDER BY distance, r.id LIMIT 3
) b ORDER BY a.observed_at DESC, a.id DESC, b.distance, b.id;
ROLLBACK;
