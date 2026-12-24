-- Replace the old rows with the rows from the CSV file. The CSV file always has the full history.
TRUNCATE alert_history;

INSERT INTO alert_history (
    alert_id, event_id, update_number, published_at, statuses, routes, header, description
)
SELECT
    alert_id,
    event_id,
    update_number,
    -- The file has New York clock time. This changes it to an exact moment.
    -- In November, one hour occurs two times. PostgreSQL uses the second one, so an event in that
    -- hour can be wrong by 60 minutes. The file does not say which hour is correct.
    date AT TIME ZONE 'America/New_York',
    coalesce(string_to_array(status_label, ' | '), '{}'),
    coalesce(string_to_array(affected, ' | '), '{}'),
    coalesce(header, ''),
    coalesce(description, '')
FROM alert_history_csv;
