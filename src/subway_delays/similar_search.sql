-- Find the past events that are most similar to a new alert.
-- <=> is the cosine distance of pgvector: 0 means the same direction, so the same meaning.
-- && is true if two arrays have a common value. The same line makes an event a little nearer.
SELECT
    e.event_id,
    e.started_at,
    e.routes,
    v.text,
    e.minutes_to_fix,
    1 - (v.embedding <=> %(vector)s::vector) AS similarity
FROM event_vectors AS v
JOIN alert_events AS e USING (event_id)
WHERE e.is_usable
    AND e.fixed_at < %(now)s  -- Only events that were over at this time. This stops a leak of the future.
ORDER BY (v.embedding <=> %(vector)s::vector)
    - CASE WHEN e.routes && %(lines)s::text[] THEN %(line_bonus)s::float8 ELSE 0 END,
    e.event_id
LIMIT %(count)s;
