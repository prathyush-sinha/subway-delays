"""Make the table for the models: one row for each usable event.

The inputs are known at the first alert. No later alert is used.
"""

import re

import pandas as pd
import psycopg

NEW_YORK = "America/New_York"
LONG_DELAY = 30  # minutes
LABEL = "long_delay"

# The first pattern that matches gives the cause, so the order is important.
CAUSES = {
    "bridge": r"bridge open|marine|boat",
    "person struck": r"struck by",
    "person on tracks": r"unauthorized|on the tracks|roadbed",
    "medical": r"medical|\bEMS\b|in need|sick|injur",
    "police": r"NYPD|police|disruptive|investigation",
    "fire": r"fire|smoke|FDNY",
    "brakes": r"brakes",
    "door": r"door",
    "signal": r"signal",
    "switch": r"switch",
    "power": r"power|third.rail",
    "rail": r"broken rail|rail\b|track condition",
    "train problem": r"mechan|train from service|remov",
    "maintenance": r"maint|replac|work equipment|inspect|clean|repair|work train",
    "crew": r"crews? (?:we have )?available",
    "weather": r"weather|storm|snow|flood|water|tree|wind",
}

QUERY = """
WITH problems AS (
    SELECT
        event_id, started_at, routes, statuses, header, description, minutes_to_fix, is_usable,
        -- Count before we remove events without an end. At the start, nobody knows which ones they are.
        count(*) OVER (
            ORDER BY started_at
            RANGE BETWEEN INTERVAL '60 minutes' PRECEDING AND CURRENT ROW
            EXCLUDE CURRENT ROW
        ) AS recent_events
    FROM alert_events
    WHERE is_unplanned AND first_state = 'active'
)
SELECT
    event_id,
    started_at,
    routes,
    array_to_string(statuses, ' | ') AS status,
    header || ' ' || regexp_replace(description, 'Planned Work Reminder.*', '') AS text,
    recent_events,
    minutes_to_fix > %s AS long_delay
FROM problems
WHERE is_usable
ORDER BY started_at, event_id
"""


def find_cause(text: str) -> str:
    for cause, pattern in CAUSES.items():
        if re.search(pattern, text, re.I):
            return cause
    return "other"


def load_table(conn: psycopg.Connection) -> pd.DataFrame:
    cursor = conn.execute(QUERY, (LONG_DELAY,))
    names = [column.name for column in cursor.description]
    table = pd.DataFrame(cursor.fetchall(), columns=names)
    table["started_at"] = pd.to_datetime(table["started_at"], utc=True).dt.tz_convert(NEW_YORK)
    table["text"] = table["text"].str.replace(r"\s+", " ", regex=True).str.strip()

    return add_inputs(table)


def add_inputs(table: pd.DataFrame) -> pd.DataFrame:
    """Add the model inputs that come from the text, the lines and the time.

    The live service uses this function too, so live events get the same inputs as past events.
    """
    table["cause"] = table["text"].map(find_cause)
    routes = table.pop("routes")
    table["line"] = [names[0] if names else "unknown" for names in routes]
    table["line_count"] = [len(names) for names in routes]
    table["both_directions"] = table["text"].str.contains("both directions", case=False)
    table["hour"] = table["started_at"].dt.hour
    table["weekday"] = table["started_at"].dt.day_of_week  # Monday is 0
    table["month"] = table["started_at"].dt.month
    return table


def split(table: pd.DataFrame, year: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Give the events before a year, and the events in that year."""
    years = table["started_at"].dt.year
    return table[years < year].copy(), table[years == year].copy()
