"""Find new live events and predict the chance of a long delay for each one."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pandas as pd
import psycopg
from psycopg.rows import dict_row

from subway_delays.feeds import ALERTS
from subway_delays.saved_model import SavedModel
from subway_delays.similar import alert_text, sql
from subway_delays.training_table import LONG_DELAY, NEW_YORK

LOOK_BACK = timedelta(days=7)  # After a stop, the service still predicts the events that it missed.
SHOW_FOR = timedelta(hours=3)  # The app shows an event for this time after its end.
STALE = timedelta(minutes=5)  # The recorder asks for the alerts once each minute.
log = logging.getLogger("live")

SAVE = """
INSERT INTO live_predictions (
    event_id, model_version, chance, rule_chance, cause, recent_events, text,
    saw_first_alert, alert_seen_at, is_live
) VALUES (
    %(event_id)s, %(model_version)s, %(chance)s, %(rule_chance)s, %(cause)s, %(recent_events)s, %(text)s,
    %(saw_first_alert)s, %(first_seen)s, %(is_live)s
)
ON CONFLICT (event_id) DO NOTHING
"""


@dataclass(frozen=True)
class Feed:
    """The last good request for the alerts."""

    polled_at: datetime | None

    def is_fresh(self, now: datetime) -> bool:
        return self.polled_at is not None and now - self.polled_at < STALE


def prepare(conn: psycopg.Connection) -> None:
    """Make the prediction table and the text functions. This does not change the recorder tables."""
    conn.execute(sql("alert_state.sql"))
    conn.execute(sql("live_tables.sql"))


def last_poll(conn: psycopg.Connection) -> Feed:
    row = conn.execute(
        "SELECT max(polled_at) FROM feed_polls WHERE feed = %s AND error IS NULL", (ALERTS,)
    ).fetchone()
    return Feed(row[0])


def load_events(conn: psycopg.Connection, since: datetime) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(sql("live_events.sql"), {"since": since}).fetchall()


def model_inputs(events: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "started_at": pd.to_datetime([e["started_at"] for e in events], utc=True).tz_convert(
                NEW_YORK
            ),
            "routes": [e["routes"] for e in events],
            "statuses": [e["statuses"] for e in events],
            "text": [alert_text(e["header"], e["description"]) for e in events],
            "recent_events": [e["recent_events"] for e in events],
        }
    )


def predict_new(
    conn: psycopg.Connection, saved: SavedModel, live_since: datetime, now: datetime | None = None
) -> int:
    """Predict each event that has no prediction yet. live_since is the time when the service started."""
    now = now or datetime.now(UTC)
    done = {row[0] for row in conn.execute("SELECT event_id FROM live_predictions")}
    # Read one more hour, because recent_events counts the hour before each event.
    events = load_events(conn, now - LOOK_BACK - timedelta(hours=1))
    new = [
        event
        for event in events
        if event["is_problem"]
        and event["event_id"] not in done
        and event["started_at"] >= now - LOOK_BACK
    ]
    if not new:
        return 0
    chances, rules, inputs = saved.predict(model_inputs(new))
    rows = [
        {
            **event,
            "model_version": saved.info["version"],
            "chance": float(chance),
            "rule_chance": float(rule),
            "cause": cause,
            "text": text,
            "is_live": event["first_seen"] >= live_since,
        }
        for event, chance, rule, cause, text in zip(
            new, chances, rules, inputs["cause"], inputs["text"], strict=True
        )
    ]
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany(SAVE, rows)
    for row in rows:
        log.info("Event %s: %.0f%% chance of a long delay", row["event_id"], 100 * row["chance"])
    return len(rows)


def status(event: dict, feed: Feed) -> str:
    """active, fixed, or ended (the MTA removed the alert and did not say that the problem is fixed)."""
    if event["fixed_at"]:
        return "fixed"
    in_feed = feed.polled_at is not None and event["last_seen"] >= feed.polled_at
    return "active" if in_feed else "ended"


def current_events(conn: psycopg.Connection, now: datetime | None = None) -> list[dict]:
    """The events for the app: active problems, and problems that ended in the last hours."""
    now = now or datetime.now(UTC)
    feed = last_poll(conn)
    with conn.cursor(row_factory=dict_row) as cur:
        predictions = {
            row["event_id"]: row
            for row in cur.execute(
                "SELECT event_id, chance, rule_chance, cause, text, predicted_at FROM live_predictions"
            )
        }
    shown = []
    for event in load_events(conn, now - LOOK_BACK):
        prediction = predictions.get(event["event_id"])
        if prediction is None:
            continue
        state = status(event, feed)
        end = event["fixed_at"] or (now if state == "active" else event["last_seen"])
        if state != "active" and now - end > SHOW_FOR:
            continue
        minutes = (end - event["started_at"]).total_seconds() / 60
        shown.append(
            {
                "event_id": event["event_id"],
                "lines": event["routes"],
                "status": state,
                "started_at": event["started_at"],
                "ended_at": None if state == "active" else end,
                "minutes": minutes,
                "is_long": minutes > LONG_DELAY,
                "text": prediction["text"],
                "latest_header": event["latest_header"],
                "latest_description": event["latest_description"],
                "latest_at": event["latest_at"],
                "cause": prediction["cause"],
                "chance": prediction["chance"],
                "rule_chance": prediction["rule_chance"],
                "predicted_at": prediction["predicted_at"],
            }
        )
    return sorted(shown, key=lambda e: (e["status"] != "active", -e["chance"]))


def count_recent(conn: psycopg.Connection, now: datetime) -> int:
    """How many problems started in the last hour?"""
    hour = timedelta(hours=1)
    return sum(e["is_problem"] for e in load_events(conn, now - hour))


def live_numbers(conn: psycopg.Connection) -> dict:
    """How fast are the predictions, and how many events do we have?"""
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            """
            SELECT
                count(*) AS predictions,
                count(*) FILTER (WHERE is_live) AS live_predictions,
                percentile_cont(0.5) WITHIN GROUP (ORDER BY seconds) FILTER (WHERE is_live)
                    AS middle_seconds,
                max(seconds) FILTER (WHERE is_live) AS slowest_seconds,
                max(predicted_at) AS last_prediction
            FROM (
                SELECT *, extract(epoch FROM predicted_at - alert_seen_at)::float8 AS seconds
                FROM live_predictions
            ) AS p
            """
        ).fetchone()
