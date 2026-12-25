-- One row for each live event, from the alerts that the recorder saved.
-- The columns have the same meaning as in alert_events, so the model gets the same inputs.
WITH versions AS (
    SELECT
        split_part(alert_id, ':', 3)::bigint AS event_id,
        alert_id,
        -- "Delays" becomes "delays" and "Part Suspended" becomes "part-suspended", as in the history.
        trim(BOTH '-' FROM regexp_replace(lower(coalesce(alert_type, '')), '[^a-z]+', '-', 'g')) AS status,
        routes,
        -- "[N][Q] trains" becomes "N Q trains", as in the history.
        regexp_replace(replace(header, '][', '] ['), '\[(\w+)\]', '\1', 'g') AS header,
        regexp_replace(replace(description, '][', '] ['), '\[(\w+)\]', '\1', 'g') AS description,
        created_at,
        coalesce(updated_at, created_at) AS updated_at,
        first_seen,
        last_seen
    FROM alert_versions
    WHERE alert_id LIKE 'lmm:alert:%%' AND created_at >= %(since)s
),
times AS (
    SELECT
        *,
        min(first_seen) OVER event AS event_first_seen,
        max(last_seen) OVER event AS event_last_seen
    FROM versions
    WINDOW event AS (PARTITION BY event_id)
),
-- One event can have an alert for each group of lines. Together they are one alert in the history.
first_alert AS (
    SELECT DISTINCT ON (event_id) event_id, header, description, updated_at
    FROM times WHERE first_seen = event_first_seen
    ORDER BY event_id, alert_id
),
first_lists AS (
    SELECT
        event_id,
        min(created_at) AS started_at,
        array_agg(DISTINCT status) AS statuses,
        (
            SELECT array_agg(DISTINCT route ORDER BY route)
            FROM times AS t, unnest(t.routes) AS route
            WHERE t.event_id = times.event_id AND t.first_seen = t.event_first_seen
        ) AS routes,
        min(event_first_seen) AS first_seen,
        min(event_last_seen) AS last_seen
    FROM times WHERE first_seen = event_first_seen
    GROUP BY event_id
),
latest_alert AS (
    SELECT DISTINCT ON (event_id) event_id, header, description, updated_at
    FROM times WHERE last_seen = event_last_seen
    ORDER BY event_id, first_seen DESC, alert_id
),
ends AS (
    SELECT event_id, min(updated_at) AS fixed_at
    FROM times
    WHERE first_seen > event_first_seen AND alert_state(header, description) = 'fixed'
    GROUP BY event_id
),
events AS (
    SELECT
        event_id,
        lists.started_at,
        lists.statuses,
        coalesce(lists.routes, '{}') AS routes,
        first.header,
        first.description,
        is_unplanned(lists.statuses)
            AND alert_state(first.header, first.description) = 'active' AS is_problem,
        first.updated_at = lists.started_at AS saw_first_alert,
        lists.first_seen,
        lists.last_seen,
        latest.header AS latest_header,
        latest.description AS latest_description,
        latest.updated_at AS latest_at,
        ends.fixed_at
    FROM first_lists AS lists
    JOIN first_alert AS first USING (event_id)
    JOIN latest_alert AS latest USING (event_id)
    LEFT JOIN ends USING (event_id)
)
SELECT
    *,
    -- Other problems that started in the 60 minutes before, as in training_table.py.
    count(*) FILTER (WHERE is_problem) OVER (
        ORDER BY started_at
        RANGE BETWEEN INTERVAL '60 minutes' PRECEDING AND CURRENT ROW
        EXCLUDE CURRENT ROW
    ) AS recent_events
FROM events
ORDER BY started_at, event_id;
