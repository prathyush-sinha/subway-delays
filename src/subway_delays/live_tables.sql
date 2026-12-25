-- One row for each live event with a prediction. We never change a prediction after we make it.
CREATE TABLE IF NOT EXISTS live_predictions (
    event_id        bigint           PRIMARY KEY,
    model_version   text             NOT NULL,
    chance          double precision NOT NULL,  -- the model: chance of more than 30 minutes
    rule_chance     double precision NOT NULL,  -- the simple rule, to compare
    cause           text             NOT NULL,
    recent_events   integer          NOT NULL,
    text            text             NOT NULL,  -- the text that the model read
    saw_first_alert boolean          NOT NULL,  -- FALSE: the recorder missed the first alert
    alert_seen_at   timestamptz      NOT NULL,  -- when the recorder first saw the event
    is_live         boolean          NOT NULL,  -- FALSE: the service was off when the alert came
    predicted_at    timestamptz      NOT NULL DEFAULT clock_timestamp()
);
