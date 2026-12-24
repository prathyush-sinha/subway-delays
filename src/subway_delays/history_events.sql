-- One row for each event, with its start and its end.
-- The start is the first alert. The end is the first later alert that says the problem is fixed.
-- A materialized view keeps its result on disk, so later queries do not repeat the text search.

DROP MATERIALIZED VIEW IF EXISTS alert_events;

CREATE MATERIALIZED VIEW alert_events AS
WITH alert_text AS MATERIALIZED (  -- MATERIALIZED: calculate this text only once
    -- Remove the planned work reminder. It is not about the current problem.
    -- Then change line breaks and double spaces to one space.
    SELECT
        *,
        regexp_replace(
            header || ' ' || regexp_replace(description, 'Planned Work Reminder.*', ''),
            '\s+', ' ', 'g'
        ) AS full_text
    FROM alert_history
),
patterns AS (
    -- ~* is a text search that ignores capital letters. \y is the edge of a word.
    -- (?!...) means "not followed by".
    SELECT
        '\ywhile (?!they|rerouted|trains? share|sharing|the trains)'
        '|\ydue to\y|because of|because\y'
        '|\yas (?:we|nypd|ems|fdny|crews|our)\y'
        '|(?:we''re|we are|crews are|are) (?:\w+ )?(?:address|investigat|request|remov|mov|respond'
        '|repair|work|perform|clean|conduct|fix|inspect|replac|get|tr|assist|mak|clear)\w*'
        '|is responding|are responding|is investigating|is conducting' AS active,
        '\yafter\y(?! \d)(?! (?:midnight|the last))|\yearlier\y'
        '|have resumed|has resumed|resumed (?:regular|normal|scheduled|making)'
        '|(?:regular|normal|scheduled) service has' AS fixed
),
matches AS MATERIALIZED (
    SELECT
        alert_text.*,
        header ~* active AS header_active,
        header ~* fixed AS header_fixed,
        full_text ~* active AS text_active,
        full_text ~* fixed AS text_fixed
    FROM alert_text CROSS JOIN patterns
),
states AS (
    -- The header decides. If the header is not clear, the full text decides.
    SELECT
        *,
        CASE
            WHEN header_fixed AND NOT header_active THEN 'fixed'
            WHEN header_active AND NOT header_fixed THEN 'active'
            WHEN text_fixed AND NOT text_active THEN 'fixed'
            WHEN text_active AND NOT text_fixed THEN 'active'
            WHEN text_active AND text_fixed THEN 'mixed'
            ELSE 'none'
        END AS state
    FROM matches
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
        array_to_string(first.statuses, '|')
            ~ 'delays|suspended|stops-skipped|express-to-local|local-to-express|reroute'
        AND array_to_string(first.statuses, '|')
            !~ 'planned|weekday|weekend|special-schedule|no-scheduled' AS is_unplanned,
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
