-- One row for each event, with its start and its end.
-- The start is the first alert. The end is the first later alert that says the problem is fixed.
-- A materialized view keeps its result on disk, so later queries do not repeat the text search.

DROP MATERIALIZED VIEW IF EXISTS alert_events;

CREATE MATERIALIZED VIEW alert_events AS
WITH states AS MATERIALIZED (  -- MATERIALIZED: do the slow text search only once
    -- alert_state() is in alert_state.sql. The live service uses the same function.
    SELECT *, alert_state(header, description) AS state FROM alert_history
),
ends AS (
    -- DISTINCT ON keeps one row for each event: the first one in the ORDER BY.
    SELECT DISTINCT ON (event_id) event_id, alert_id, published_at
    FROM states
    WHERE state = 'fixed' AND update_number > 0
    ORDER BY event_id, update_number
),
counts AS (
    SELECT event_id, count(*) AS alert_count FROM alert_history GROUP BY event_id
),
events AS (
    SELECT
        first.event_id,
        -- Known at the start. A model can use these columns.
        first.alert_id AS first_alert_id,
        first.published_at AS started_at,
        first.statuses,
        first.routes,
        first.header,
        first.description,
        first.state AS first_state,
        is_unplanned(first.statuses) AS is_unplanned,
        -- Known only later. A model must not use these columns as input.
        counts.alert_count,
        ends.alert_id AS end_alert_id,
        ends.published_at AS fixed_at,
        extract(epoch FROM ends.published_at - first.published_at)::float8 / 60 AS minutes_to_fix
    FROM states AS first
    JOIN counts USING (event_id)
    LEFT JOIN ends USING (event_id)  -- LEFT JOIN keeps events that have no "fixed" alert
    WHERE first.update_number = 0
)
SELECT
    *,
    -- Usable: a real problem, still active at the start, fixed after 1 minute to 24 hours.
    is_unplanned
        AND first_state = 'active'
        AND coalesce(minutes_to_fix BETWEEN 1 AND 1440, false) AS is_usable
FROM events;

CREATE UNIQUE INDEX alert_events_event ON alert_events (event_id);
CREATE INDEX alert_events_started ON alert_events (started_at);
