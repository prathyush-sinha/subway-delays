"""Compare the models in models.py with the simple rule.

Default: learn from the events before 2025 and score 2025. Use this while you change the models.
With --test: learn from the events before 2026 and score 2026. Use this at the end.
"""

import argparse

import numpy as np
import pandas as pd

from subway_delays.db import connect
from subway_delays.models import MODELS, simple_rule
from subway_delays.scoring import auc_gain, chance_check, score
from subway_delays.training_table import LABEL, load_table, split

TUNE_YEAR = 2025
TEST_YEAR = 2026


def predict(model, past: pd.DataFrame, new: pd.DataFrame) -> np.ndarray:
    """Run a model. It does not get the answers for the new events."""
    chance = np.asarray(model(past.copy(), new.drop(columns=LABEL)), dtype=float)
    if chance.shape != (len(new),):
        raise ValueError(f"{model.__name__} must give one chance for each new event.")
    if not ((chance >= 0) & (chance <= 1)).all():
        raise ValueError(f"{model.__name__} must give chances from 0 to 1, with no empty values.")
    return chance


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", help="score the 2026 test events")
    year = TEST_YEAR if parser.parse_args().test else TUNE_YEAR

    with connect() as conn:
        past, new = split(load_table(conn), year)
    actual = new[LABEL].to_numpy(dtype=bool)
    print(f"Learn from {len(past):,} events before {year}. Score {len(new):,} events in {year}.")
    print(f"Long delays in {year}: {actual.mean():.1%}\n")

    models = {"Simple rule": simple_rule, **MODELS}
    chances = {name: predict(model, past, new) for name, model in models.items()}
    scores = pd.DataFrame({name: score(actual, chance) for name, chance in chances.items()}).T
    print(scores.to_string(float_format="{:.3f}".format))

    for name, chance in chances.items():
        print(f"\n{name}: predicted chance and actual share, in ten equal groups")
        print(chance_check(actual, chance).to_string(index=False, float_format="{:.3f}".format))

    print("\nAUC gain over the simple rule")
    for name, chance in chances.items():
        if name == "Simple rule":
            continue
        gain, low, high = auc_gain(actual, chances["Simple rule"], chance, new["started_at"])
        print(f"{name}: {gain:+.3f} (95% range {low:+.3f} to {high:+.3f})")
        if year == TEST_YEAR:
            print("PASSED" if low > 0 else "NOT PASSED", "- the low end must be more than 0")


if __name__ == "__main__":
    main()
