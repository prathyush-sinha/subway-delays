"""Test if the first alert can predict the extra wait of riders.

Default: learn from September 2026 and score October. Use this to choose settings.
With --test: learn from September and October, and score November. Use this at the end.
"""

import argparse

import lightgbm as lgb
import numpy as np
import pandas as pd
import psycopg

from subway_delays.db import connect
from subway_delays.models import table_inputs, text_inputs
from subway_delays.scoring import error_drop
from subway_delays.training_table import LABEL, NEW_YORK, load_table

TARGET = "extra_minutes"
MIN_EVENTS = 20  # A cause with fewer past events uses the median of all past events.
# The table has few events, so the trees are small. We chose these settings on October.
SETTINGS = {
    "objective": "l1",  # The model learns the middle value. A few very long waits do not move it.
    "n_estimators": 100,
    "learning_rate": 0.03,
    "num_leaves": 7,
    "min_child_samples": 40,
    "colsample_bytree": 0.5,
    "subsample": 0.8,
    "subsample_freq": 1,
    "random_state": 0,
    "n_jobs": 2,
    "verbose": -1,
}


def load_waits(conn: psycopg.Connection) -> pd.DataFrame:
    """The inputs of each measured event, and its extra wait against normal days."""
    rows = conn.execute("SELECT event_id, extra_wait - normal_day_wait FROM event_waits").fetchall()
    waits = pd.DataFrame(rows, columns=["event_id", TARGET])
    # The length of the delay is known only later, so it must not be an input.
    return load_table(conn).drop(columns=LABEL).merge(waits, on="event_id")


def split_month(table: pd.DataFrame, month: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Give the events before a month of 2026, and the events in that month."""
    start = pd.Timestamp(year=2026, month=month, day=1, tz=NEW_YORK)
    end = start + pd.DateOffset(months=1)
    times = table["started_at"]
    return table[times < start].copy(), table[(times >= start) & (times < end)].copy()


def same_for_all(past: pd.DataFrame, new: pd.DataFrame) -> np.ndarray:
    """The median extra wait of all past events."""
    return np.full(len(new), past[TARGET].median())


def cause_rule(past: pd.DataFrame, new: pd.DataFrame) -> np.ndarray:
    """The median extra wait of past events with the same cause."""
    causes = past.groupby("cause")[TARGET].agg(["median", "size"])
    usual = causes.loc[causes["size"] >= MIN_EVENTS, "median"]
    return new["cause"].map(usual).fillna(past[TARGET].median()).to_numpy()


def wait_model(past: pd.DataFrame, new: pd.DataFrame) -> np.ndarray:
    """LightGBM on the table columns and the alert text."""
    past_table, new_table = table_inputs(past, new)
    past_text, new_text = text_inputs(past, new)
    model = lgb.LGBMRegressor(**SETTINGS).fit(past_table.join(past_text), past[TARGET])
    return model.predict(new_table.join(new_text))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", help="score the November test events")
    test = parser.parse_args().test

    with connect() as conn:
        past, new = split_month(load_waits(conn), 11 if test else 10)
    actual = new[TARGET].to_numpy()
    inputs = new.drop(columns=TARGET)
    print(f"Learn from {len(past):,} events. Score {len(new):,} events in "
          f"{'November' if test else 'October'} 2026.\n")

    methods = {
        "Same for all": same_for_all,
        "Usual for the cause": cause_rule,
        "Table and text model": wait_model,
    }
    errors = {}
    print(f"{'Method':22}{'Average error':>14}{'Middle error':>14}{'Order':>8}")
    for name, method in methods.items():
        predicted = method(past, inputs)
        errors[name] = np.abs(actual - predicted)
        # Order: 1 means the longest waits get the highest predictions. 0 means no relation.
        order = 0.0
        if np.ptp(predicted) > 0:
            order = pd.Series(predicted).corr(pd.Series(actual), method="spearman")
        print(f"{name:22}{errors[name].mean():14.2f}{np.median(errors[name]):14.2f}{order:8.2f}")

    model = errors["Table and text model"]
    print("\nHow much smaller is the average error of the model, in minutes?")
    for name in ("Same for all", "Usual for the cause"):
        drop, low, high = error_drop(errors[name], model, new["started_at"])
        print(f"Against '{name}': {drop:+.2f} (95% range {low:+.2f} to {high:+.2f})")
    if test:  # The last comparison is with the usual wait for the cause.
        print("PASSED" if low > 0 else "NOT PASSED", "- the low end must be more than 0")


if __name__ == "__main__":
    main()
