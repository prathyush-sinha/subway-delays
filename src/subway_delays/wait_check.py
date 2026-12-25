"""Measure the extra wait of each event, save it in the database, and do the check of step 5.

The check: long delays show a clearly longer wait than normal days.
"""

import re
from dataclasses import dataclass

import numpy as np
import pandas as pd
import psycopg

from subway_delays.db import PROJECT_ROOT, connect

WAITS = PROJECT_ROOT / "data" / "line_waits"
STEP = 300  # seconds, the same as in the Spark job
BEFORE = 2  # Start 10 minutes before the first alert. The MTA sees a problem before it reports it.
MIN_OTHER_DAYS = 5
LONG_DELAY = 30  # minutes
CLEAR_DIFFERENCE = 1.0  # minutes. The low end of the likely range must be above this.
NEW_YORK = "America/New_York"

TABLE = """
CREATE TABLE event_waits (
    event_id           bigint  PRIMARY KEY,
    extra_wait         float8  NOT NULL,  -- the longest extra wait during the event, in minutes
    normal_day_wait    float8  NOT NULL,  -- the same number on other days: the median
    other_days         integer NOT NULL   -- how many other days we compared
)
"""


@dataclass
class Waits:
    """The extra wait on each line and direction. Position 0 is the time "start"."""

    start: int
    lines: dict[tuple[str, int], np.ndarray]


def load_waits(frame: pd.DataFrame) -> Waits:
    start = int(frame["time"].min())
    size = (int(frame["time"].max()) - start) // STEP + 1
    lines = {}
    for line, rows in frame.groupby(["route", "direction"]):
        values = np.full(size, np.nan)
        values[(rows["time"].to_numpy() - start) // STEP] = rows["extra_minutes"]
        lines[line] = values
    return Waits(start, lines)


def find_directions(header: str) -> list[int]:
    """0 is north and 1 is south. If the alert does not say it, use both."""
    if re.search(r"both dir", header, re.I):
        return [0, 1]
    north = re.search(r"\b(northbound|uptown)\b", header, re.I)
    south = re.search(r"\b(southbound|downtown)\b", header, re.I)
    if bool(north) == bool(south):
        return [0, 1]
    return [0] if north else [1]


def longest_wait(waits: Waits, lines: list, start: int, end: int) -> float:
    """The longest extra wait on any of the lines. The result is NaN if a part is not known."""
    first = (start - waits.start) // STEP - BEFORE
    last = -(-(end - waits.start) // STEP)  # round up
    if first < 0 or last >= len(next(iter(waits.lines.values()))):
        return np.nan
    parts = np.array([waits.lines[line][first : last + 1] for line in lines])
    parts = parts[~np.isnan(parts).any(axis=1)]
    return float(parts.max()) if len(parts) else np.nan


def measure(events: pd.DataFrame, waits: Waits, days: dict[str, list]) -> pd.DataFrame:
    """Compare each event with the same clock time on all other days of the same type."""
    result = []
    for event in events.itertuples():
        routes = {route.removesuffix("X") for route in event.routes}
        directions = find_directions(event.header)
        lines = [line for line in waits.lines if line[0] in routes and line[1] in directions]
        if not lines:
            continue
        start = event.started_at.tz_convert(NEW_YORK)
        length = int((event.fixed_at - event.started_at).total_seconds())
        found = longest_wait(waits, lines, int(start.timestamp()), int(start.timestamp()) + length)
        if np.isnan(found):
            continue
        clock = start.tz_localize(None) - start.tz_localize(None).normalize()
        same_type = next((d for d in days.values() if start.date() in d), [])
        others = []
        for day in same_type:
            if day != start.date():
                other = (pd.Timestamp(day) + clock).tz_localize(
                    NEW_YORK, ambiguous=True, nonexistent="shift_forward"
                )
                other = int(other.timestamp())
                others.append(longest_wait(waits, lines, other, other + length))
        others = [wait for wait in others if not np.isnan(wait)]
        if len(others) >= MIN_OTHER_DAYS:
            result.append((event.event_id, found, float(np.median(others)), len(others)))
    names = ["event_id", "extra_wait", "normal_day_wait", "other_days"]
    return pd.DataFrame(result, columns=names)


def likely_range(values: pd.Series, dates: pd.Series, rounds: int = 2000) -> tuple[float, float]:
    """The 95% range of the median. We draw full days, because events on one day are related."""
    groups = [group.to_numpy() for _, group in values.groupby(dates)]
    random = np.random.default_rng(0)
    medians = [
        np.median(np.concatenate([groups[i] for i in random.integers(len(groups), size=len(groups))]))
        for _ in range(rounds)
    ]
    low, high = np.percentile(medians, [2.5, 97.5])
    return float(low), float(high)


def read_events(conn: psycopg.Connection, first: int, last: int) -> pd.DataFrame:
    rows = conn.execute(
        """
        SELECT event_id, started_at, fixed_at, minutes_to_fix, routes, header
        FROM alert_events
        WHERE is_usable AND started_at >= to_timestamp(%s) AND fixed_at <= to_timestamp(%s)
        ORDER BY event_id
        """,
        (first, last),
    ).fetchall()
    names = ["event_id", "started_at", "fixed_at", "minutes_to_fix", "routes", "header"]
    events = pd.DataFrame(rows, columns=names)
    for name in ("started_at", "fixed_at"):
        events[name] = pd.to_datetime(events[name], utc=True)
    return events


def save(conn: psycopg.Connection, measured: pd.DataFrame) -> None:
    """Replace the old results. If a step fails, the database keeps them."""
    with conn.transaction():
        conn.execute("DROP TABLE IF EXISTS event_waits")
        conn.execute(TABLE)
        with conn.cursor().copy("COPY event_waits FROM STDIN") as copy:
            for row in measured.itertuples(index=False):
                copy.write_row(row)


def main() -> None:
    frame = pd.read_parquet(WAITS)
    waits = load_waits(frame)
    local = pd.to_datetime(frame["time"], unit="s", utc=True).dt.tz_convert(NEW_YORK)
    days = {
        kind: sorted(dates.unique())
        for kind, dates in local.dt.date.groupby(frame["day_type"])
        if kind != "holiday"
    }
    with connect() as conn:
        events = read_events(conn, waits.start, int(frame["time"].max()))
        measured = measure(events, waits, days)
        save(conn, measured)

    print(f"Usable events in these days: {len(events):,}. Measured: {len(measured):,}.\n")
    result = measured.merge(events, on="event_id")
    result["difference"] = result["extra_wait"] - result["normal_day_wait"]
    result["date"] = result["started_at"].dt.tz_convert(NEW_YORK).dt.date
    minutes = result["minutes_to_fix"]
    groups = {
        "10 minutes or less": minutes <= 10,
        "10 to 30 minutes": (minutes > 10) & (minutes <= LONG_DELAY),
        "more than 30 minutes": minutes > LONG_DELAY,
    }
    print("Longest extra wait, in minutes (the middle event of each group)")
    print(f"{'Delay':22}{'Events':>8}{'Event':>8}{'Normal day':>12}{'Difference':>12}   95% range")
    for name, chosen in groups.items():
        group = result[chosen]
        low, high = likely_range(group["difference"], group["date"])
        print(
            f"{name:22}{len(group):8,}{group['extra_wait'].median():8.1f}"
            f"{group['normal_day_wait'].median():12.1f}{group['difference'].median():12.1f}"
            f"   {low:.1f} to {high:.1f}"
        )
    # The last group has the long delays.
    share = (group["difference"] > 0).mean()
    print(f"\n{share:.0%} of the long delays had a longer wait than the middle normal day.")
    passed = low > CLEAR_DIFFERENCE
    print(f"{'PASSED' if passed else 'NOT PASSED'}: the low end of the range for long delays is "
          f"{low:.1f} minutes. It must be more than {CLEAR_DIFFERENCE:.0f}.")


if __name__ == "__main__":
    main()
