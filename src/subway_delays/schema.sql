-- Tables for the live recorder. The recorder runs this file each time it starts.

-- One row for each request to a feed. This shows gaps in the recording.
CREATE TABLE IF NOT EXISTS feed_polls (
    feed       text        NOT NULL,
    polled_at  timestamptz NOT NULL,
    feed_time  timestamptz,           -- when the MTA made the data; NULL if the request failed
    error      text,                  -- NULL if the request worked
    PRIMARY KEY (feed, polled_at)
);

-- One row for each version of an alert. An alert changes when the MTA updates it.
CREATE TABLE IF NOT EXISTS alert_versions (
    alert_id     text        NOT NULL,  -- for example lmm:alert:281802:26
    content_hash text        NOT NULL,
    event_id     text,                  -- for example 281802; one event can have several alerts
    alert_type   text,                  -- for example Delays
    routes       text[]      NOT NULL,
    header       text        NOT NULL,
    description  text        NOT NULL,
    created_at   timestamptz,           -- MTA time
    updated_at   timestamptz,           -- MTA time
    first_seen   timestamptz NOT NULL,  -- our time: a live model could not know the alert earlier
    last_seen    timestamptz NOT NULL,
    raw          jsonb       NOT NULL,
    PRIMARY KEY (alert_id, content_hash)
);
CREATE INDEX IF NOT EXISTS alert_versions_event ON alert_versions (event_id);

-- One row for each stop of each train. The train leaves a stop when its next stop appears.
CREATE TABLE IF NOT EXISTS train_stops (
    start_date date        NOT NULL,
    trip_id    text        NOT NULL,
    stop_id    text        NOT NULL,   -- the last letter is the direction, N or S
    route_id   text        NOT NULL,
    first_seen timestamptz NOT NULL,   -- first feed time when this was the current or next stop
    last_seen  timestamptz NOT NULL,   -- last feed time when this was the current or next stop
    arrived_at timestamptz,            -- NULL if no request saw the train stopped here
    PRIMARY KEY (start_date, trip_id, stop_id)
);
CREATE INDEX IF NOT EXISTS train_stops_stop ON train_stops (stop_id, first_seen);
