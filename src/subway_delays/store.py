"""Save feed snapshots in the database."""

from importlib.resources import files

import psycopg

from subway_delays.feeds import ALERTS, Snapshot

SAVE_POLL = """
INSERT INTO feed_polls (feed, polled_at, feed_time, error) VALUES (%s, %s, %s, %s)
"""

SAVE_ALERT = """
INSERT INTO alert_versions (
    alert_id, content_hash, event_id, alert_type, routes, header, description,
    created_at, updated_at, first_seen, last_seen, raw
) VALUES (
    %(alert_id)s, %(content_hash)s, %(event_id)s, %(alert_type)s, %(routes)s, %(header)s,
    %(description)s, %(created_at)s, %(updated_at)s, %(seen)s, %(seen)s, %(raw)s
)
ON CONFLICT (alert_id, content_hash) DO UPDATE SET last_seen = excluded.last_seen
"""

SAVE_TRAIN = """
INSERT INTO train_stops (
    start_date, trip_id, stop_id, route_id, first_seen, last_seen, arrived_at
) VALUES (
    %(start_date)s, %(trip_id)s, %(stop_id)s, %(route_id)s, %(seen)s, %(seen)s, %(arrived_at)s
)
ON CONFLICT (start_date, trip_id, stop_id) DO UPDATE SET
    last_seen = greatest(train_stops.last_seen, excluded.last_seen),
    arrived_at = coalesce(train_stops.arrived_at, excluded.arrived_at)
"""


def create_tables(conn: psycopg.Connection) -> None:
    conn.execute(files("subway_delays").joinpath("schema.sql").read_text(encoding="utf-8"))


def save(conn: psycopg.Connection, snapshot: Snapshot) -> None:
    """Save one snapshot. Either all of its rows are saved, or none."""
    is_alerts = snapshot.feed == ALERTS
    seen = snapshot.polled_at if is_alerts else snapshot.feed_time
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            SAVE_POLL, (snapshot.feed, snapshot.polled_at, snapshot.feed_time, snapshot.error)
        )
        cur.executemany(
            SAVE_ALERT if is_alerts else SAVE_TRAIN,
            [{**row, "seen": seen} for row in snapshot.rows],
        )
