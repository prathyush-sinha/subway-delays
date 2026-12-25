import numpy as np
import pandas as pd

from subway_delays import wait_model
from subway_delays.scoring import error_drop


def test_split_uses_new_york_months():
    times = pd.to_datetime(
        ["2026-10-01 03:30", "2026-10-01 04:30", "2026-11-01 03:30", "2026-11-01 04:30"], utc=True
    )
    table = pd.DataFrame({"started_at": times.tz_convert("America/New_York")})
    past, new = wait_model.split_month(table, 10)
    assert (list(past.index), list(new.index)) == ([0], [1, 2])


def test_cause_rule_uses_the_median_and_ignores_small_groups():
    past = pd.DataFrame(
        {
            "cause": ["door"] * 20 + ["fire"] * 2,
            wait_model.TARGET: [1.0] * 19 + [500.0] + [30.0] * 2,
        }
    )
    new = pd.DataFrame({"cause": ["door", "fire", "bridge"]})
    assert list(wait_model.cause_rule(past, new)) == [1.0, 1.0, 1.0]


def test_error_drop():
    days = pd.Series(pd.date_range("2026-11-01", periods=40, freq="12h", tz="America/New_York"))
    rule = np.full(40, 5.0)
    assert error_drop(rule, np.full(40, 3.0), days) == (2, 2, 2)
    assert error_drop(rule, rule, days) == (0, 0, 0)


def test_model_learns_a_clear_pattern():
    random = np.random.default_rng(0)
    cause = random.choice(["switch", "door"], 400)
    table = pd.DataFrame(
        {
            "cause": cause,
            "line": "A",
            "status": "delays",
            "text": [f"A trains are delayed due to a {name} problem." for name in cause],
            "line_count": 1,
            "both_directions": False,
            "recent_events": random.integers(0, 5, 400),
            "hour": random.integers(0, 24, 400),
            "weekday": 1,
            "month": 9,
            wait_model.TARGET: np.where(cause == "switch", 20.0, 2.0),
        }
    )
    predicted = wait_model.wait_model(table[:300], table[300:].drop(columns=wait_model.TARGET))
    switch = cause[300:] == "switch"
    assert predicted[switch].mean() > predicted[~switch].mean() + 5
