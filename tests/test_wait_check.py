from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from subway_delays import wait_check as check


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("Northbound 4 trains are delayed", [0]),
        ("Downtown C E trains are delayed", [1]),
        ("A trains are delayed in both directions", [0, 1]),
        ("Coney Island-bound F trains are delayed", [0, 1]),
        ("Uptown and downtown 1 trains are delayed", [0, 1]),
    ],
)
def test_find_directions(header, expected):
    assert check.find_directions(header) == expected


def test_event_is_compared_with_the_same_time_on_other_days():
    midnight = pd.Timestamp("2026-09-14", tz=check.NEW_YORK)  # a Monday, and four more weekdays
    times = np.arange(5 * 288 * 2) * 300 + int(midnight.timestamp())
    frame = pd.DataFrame({"route": "4", "direction": 0, "time": times, "extra_minutes": 1.0})
    more = [date(2026, 9, 14) + timedelta(days=number) for number in range(8)]
    start = pd.Timestamp("2026-09-15 08:00", tz=check.NEW_YORK).tz_convert("UTC")
    during = frame["time"].between(start.timestamp(), start.timestamp() + 1200)
    frame.loc[during, "extra_minutes"] = 20.0
    events = pd.DataFrame(
        {
            "event_id": [1, 2],
            "started_at": [start, start],
            "fixed_at": [start + pd.Timedelta(minutes=40)] * 2,
            "routes": [["4X"], ["Z"]],  # we have no waits for the Z
            "header": ["Uptown 4 trains are delayed"] * 2,
        }
    )
    measured = check.measure(events, check.load_waits(frame), {"weekday": more})
    assert measured.values.tolist() == [[1, 20.0, 1.0, 7]]


def test_unknown_wait_gives_no_result():
    waits = check.Waits(0, {("4", 0): np.array([1.0, 1.0, 1.0, np.nan, 1.0, 1.0])})
    assert np.isnan(check.longest_wait(waits, [("4", 0)], 600, 900))
    assert np.isnan(check.longest_wait(waits, [("4", 0)], 300, 600))  # before the first time


def test_save_replaces_old_results(conn):
    table = pd.DataFrame(
        {"event_id": [1], "extra_wait": [20.0], "normal_day_wait": [1.0], "other_days": [7]}
    )
    check.save(conn, table)
    check.save(conn, table)
    assert conn.execute("SELECT * FROM event_waits").fetchall() == [(1, 20.0, 1.0, 7)]
