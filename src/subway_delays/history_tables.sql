-- Tables for the MTA alert history. The recorder does not use this file.

-- One row for each alert that the MTA published. An event has one or more alerts.
CREATE TABLE IF NOT EXISTS alert_history (
    alert_id      bigint      PRIMARY KEY,
    event_id      bigint      NOT NULL,
    update_number integer     NOT NULL,  -- 0 is the first alert of an event
    published_at  timestamptz NOT NULL,
    statuses      text[]      NOT NULL,  -- for example {delays}
    routes        text[]      NOT NULL,  -- for example {C,E}
    header        text        NOT NULL,
    description   text        NOT NULL,
    UNIQUE (event_id, update_number)     -- this also makes the search for one event fast
);
