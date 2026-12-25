"""Score the live predictions of four weeks. This is the check for step 9.

Before the end of the test, this shows only counts and gaps. The scores stay hidden, so nobody can
change the model or the limit because of them. This script only reads the database.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import psycopg

from subway_delays.db import PROJECT_ROOT, connect
from subway_delays.feeds import ALERTS
from subway_delays.gaps import STALE, find_gaps
from subway_delays.live import load_events
from subway_delays.scoring import auc_gain, chance_check, score
from subway_delays.training_table import LABEL, LONG_DELAY, NEW_YORK

START = datetime(2026, 12, 25, 4, tzinfo=ZoneInfo(NEW_YORK))
END = datetime(2027, 1, 22, 4, tzinfo=ZoneInfo(NEW_YORK))
LONGEST = timedelta(days=1)  # The history uses the same limit: a longer event is not usable.
SHORTEST = timedelta(minutes=1)
SCORE_FROM = END + LONGEST  # Then the last events had the time to end.

# We set this limit before we saw a live score. docs/live-score.md gives the reasons.
AUC_LIMIT = 0.80

RESULT_FILE = PROJECT_ROOT / "checks" / "live_score.csv"


@dataclass
class LiveTest:
    events: pd.DataFrame  # the usable events, with the predictions and the real result
    counts: dict[str, int]  # what happened to each problem
    versions: list[str]  # the models that made the predictions


def load_test(
    conn: psycopg.Connection, now: datetime, start: datetime = START, end: datetime = END
) -> LiveTest:
    """Match each prediction with the real length of the event."""
    predictions = {
        event_id: (version, chance, rule, first)
        for event_id, version, chance, rule, first in conn.execute(
            "SELECT event_id, model_version, chance, rule_chance, saw_first_alert FROM live_predictions"
        )
    }
    counts = dict.fromkeys(
        ["usable", "not finished", "no 'fixed' alert", "first alert missed", "no prediction"], 0
    )
    rows, versions = [], set()
    for event in load_events(conn, start):
        if not event["is_problem"] or not start <= event["started_at"] < end:
            continue
        if event["event_id"] not in predictions:
            counts["no prediction"] += 1
            continue
        version, chance, rule, saw_first_alert = predictions[event["event_id"]]
        versions.add(version)
        fixed_at = event["fixed_at"]
        length = fixed_at - event["started_at"] if fixed_at else None
        if not saw_first_alert:
            counts["first alert missed"] += 1
        elif length is None and now - event["started_at"] <= LONGEST:
            counts["not finished"] += 1
        elif length is None or not SHORTEST <= length <= LONGEST:
            counts["no 'fixed' alert"] += 1
        else:
            counts["usable"] += 1
            minutes = length / timedelta(minutes=1)
            rows.append(
                (event["event_id"], event["started_at"], chance, rule, minutes, minutes > LONG_DELAY)
            )
    columns = ["event_id", "started_at", "chance", "rule_chance", "minutes", LABEL]
    events = pd.DataFrame(rows, columns=columns)
    events["started_at"] = pd.to_datetime(events["started_at"], utc=True).dt.tz_convert(NEW_YORK)
    return LiveTest(events, counts, sorted(versions))


def recording_gaps(conn: psycopg.Connection, now: datetime) -> list[tuple[datetime, datetime]]:
    """Periods of more than 30 minutes in the test without alerts. Problems in them can be lost."""
    until = min(now, SCORE_FROM)
    if until <= START:
        return []
    polls = conn.execute(
        """
        SELECT polled_at FROM feed_polls
        WHERE feed = %s AND error IS NULL AND polled_at BETWEEN %s AND %s AND polled_at - feed_time <= %s
        """,
        (ALERTS, START, until, STALE),
    )
    return find_gaps([row[0] for row in polls], START, until)


def passed(auc: float, gain_low: float) -> bool:
    return auc >= AUC_LIMIT and gain_low > 0


def show_scores(events: pd.DataFrame) -> bool:
    actual = events[LABEL].to_numpy(dtype=bool)
    chance, rule = events["chance"].to_numpy(), events["rule_chance"].to_numpy()
    scores = {"Simple rule": score(actual, rule), "Live model": score(actual, chance)}
    print(f"\nLong delays: {actual.sum():,} of {len(actual):,} ({actual.mean():.1%})")
    print(pd.DataFrame(scores).T.to_string(float_format="{:.3f}".format))

    print("\nLive model: predicted chance and actual share, in five equal groups")
    print(chance_check(actual, chance, 5).to_string(index=False, float_format="{:.3f}".format))

    # Four weeks are too few to draw weeks, so we draw days.
    gain, low, high = auc_gain(actual, rule, chance, events["started_at"], period="%Y-%m-%d")
    auc = scores["Live model"]["AUC"]
    print(f"\nAUC gain over the simple rule: {gain:+.3f} (95% range {low:+.3f} to {high:+.3f})")
    print(f"The limit: AUC of {AUC_LIMIT:.2f} or more, and the low end of the gain is more than 0.")
    result = passed(auc, low)
    print("PASSED" if result else "NOT PASSED")
    return result


def report(test: LiveTest, gaps: list, now: datetime, path: Path = RESULT_FILE) -> None:
    print(f"Test: {START:%b %d, %Y %H:%M} to {END:%b %d, %Y %H:%M}, New York time")
    print(f"Problems so far: {sum(test.counts.values()):,}")
    for name, number in test.counts.items():
        print(f"    {number:6,} {name}")
    print(f"Gaps of more than 30 minutes in the recording: {len(gaps)}")
    zone = ZoneInfo(NEW_YORK)
    for a, b in gaps:
        print(f"    {a.astimezone(zone):%Y-%m-%d %H:%M} to {b.astimezone(zone):%Y-%m-%d %H:%M}")
    if len(test.versions) > 1:
        print(f"WARNING: more than one model made the predictions: {', '.join(test.versions)}")

    if now < SCORE_FROM:
        print(f"\nThe scores stay hidden until {SCORE_FROM:%b %d, %Y %H:%M}, New York time.")
        return
    if test.events[LABEL].nunique() < 2:
        print("\nThere is no score. It needs long delays and short delays.")
        return
    show_scores(test.events)
    path.parent.mkdir(exist_ok=True)
    test.events.to_csv(path, index=False, lineterminator="\n")
    print(f"Saved the events in {path}")


def main() -> None:
    now = datetime.now(UTC)
    with connect() as conn:
        conn.read_only = True
        report(load_test(conn, now), recording_gaps(conn, now), now)


if __name__ == "__main__":
    main()
