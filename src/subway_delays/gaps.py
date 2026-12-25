"""Check the live recording for gaps. This is the check for step 2."""

from datetime import UTC, datetime, timedelta

import psycopg

from subway_delays.db import connect
from subway_delays.feeds import ALERTS, FEEDS

WINDOW = timedelta(days=7)
LARGE_GAP = timedelta(minutes=30)
# A train feed changes every few seconds, so old data means a problem.
# The alert feed can stay the same for an hour when there is no news, so its age tells us nothing.
STALE_TRAINS = timedelta(minutes=10)


def find_gaps(
    times: list[datetime], start: datetime, end: datetime, limit: timedelta = LARGE_GAP
) -> list[tuple[datetime, datetime]]:
    """Return each period between start and end that is longer than the limit and has no data."""
    points = [start, *sorted(times), end]
    return [(a, b) for a, b in zip(points, points[1:]) if b - a > limit]


def good_polls(
    conn: psycopg.Connection, start: datetime, end: datetime
) -> dict[str, list[datetime]]:
    """Return the times of the good requests between start and end, for each feed."""
    good = {feed: [] for feed in FEEDS}
    for feed, polled_at in conn.execute(
        """
        SELECT feed, polled_at FROM feed_polls
        WHERE error IS NULL AND polled_at BETWEEN %s AND %s
            AND (feed = %s OR polled_at - feed_time <= %s)
        """,
        (start, end, ALERTS, STALE_TRAINS),
    ):
        good.setdefault(feed, []).append(polled_at)
    return good


def main() -> None:
    now = datetime.now(UTC)
    with connect() as conn:
        first = conn.execute("SELECT min(polled_at) FROM feed_polls").fetchone()[0]
        if first is None:
            raise SystemExit("There is no recorded data yet.")
        start = max(first, now - WINDOW)
        good = good_polls(conn, start, now)
        alerts, stops, size = conn.execute(
            """
            SELECT (SELECT count(*) FROM alert_versions), (SELECT count(*) FROM train_stops),
                   pg_size_pretty(pg_database_size(current_database()))
            """
        ).fetchone()

    print(f"Recorded: {(now - first) / timedelta(days=1):.1f} days")
    print(f"Saved: {alerts:,} alert versions, {stops:,} train stops, {size} in the database\n")
    gap_count = 0
    for feed, times in good.items():
        gaps = find_gaps(times, start, now)
        gap_count += len(gaps)
        print(f"{feed:15} {len(times):6,} good requests, {len(gaps)} large gaps")
        for a, b in gaps:
            minutes = (b - a) / timedelta(minutes=1)
            print(f"    {a.astimezone():%Y-%m-%d %H:%M} to {b.astimezone():%Y-%m-%d %H:%M} ({minutes:.0f} min)")

    if gap_count:
        print("\nNOT PASSED: there is a gap of more than 30 minutes in the last 7 days.")
    elif now - first < WINDOW:
        print("\nGOOD SO FAR: no large gaps. The check needs 7 days.")
    else:
        print("\nPASSED: 7 days with no large gaps.")


if __name__ == "__main__":
    main()
