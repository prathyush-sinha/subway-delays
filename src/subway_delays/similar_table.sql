-- One row for each past event that we can search. Its outcome is known.
-- This is a table, not a part of alert_events, because a new history load makes alert_events again.
CREATE TABLE IF NOT EXISTS event_vectors (
    event_id  bigint      PRIMARY KEY,
    text      text        NOT NULL,  -- the first alert only
    embedding vector(384) NOT NULL   -- the meaning of the text, from the model all-MiniLM-L6-v2
);
