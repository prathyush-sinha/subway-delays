"""Score the chance of a long delay, and compare a model with the simple rule."""

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score


def score(actual: np.ndarray, chance: np.ndarray) -> dict[str, float]:
    """AUC and precision: higher is better. Brier: lower is better."""
    top = np.argsort(-chance, kind="stable")[: max(len(chance) // 10, 1)]
    return {
        "AUC": roc_auc_score(actual, chance),
        "Average precision": average_precision_score(actual, chance),
        "Brier": brier_score_loss(actual, chance),
        # Of the 10% of events with the highest chance, how many were long delays?
        "Top 10% correct": actual[top].mean(),
    }


def auc_gain(
    actual: np.ndarray,
    rule: np.ndarray,
    model: np.ndarray,
    started_at: pd.Series,
    rounds: int = 1000,
    period: str = "%G-%V",
) -> tuple[float, float, float]:
    """The AUC of the model minus the AUC of the rule, with the low and high end of the 95% range.

    We draw full weeks, because events near each other in time are related.
    A short test does not have enough weeks. Use period="%Y-%m-%d" to draw full days.
    """
    gain = roc_auc_score(actual, model) - roc_auc_score(actual, rule)
    weeks = started_at.dt.strftime(period).to_numpy()
    groups = [np.flatnonzero(weeks == week) for week in np.unique(weeks)]
    random = np.random.default_rng(0)
    gains = []
    for _ in range(rounds):
        rows = np.concatenate([groups[i] for i in random.integers(len(groups), size=len(groups))])
        if actual[rows].min() != actual[rows].max():  # AUC needs long and short delays
            gains.append(
                roc_auc_score(actual[rows], model[rows]) - roc_auc_score(actual[rows], rule[rows])
            )
    low, high = np.percentile(gains, [2.5, 97.5])
    return float(gain), float(low), float(high)


def chance_check(actual: np.ndarray, chance: np.ndarray, groups: int = 10) -> pd.DataFrame:
    """Is a "70% chance" right about 70% of the time? Each group has about the same size."""
    rows = pd.DataFrame({"predicted": chance, "actual": actual.astype(float)})
    group = pd.qcut(rows["predicted"].rank(method="first"), groups, labels=False)
    return rows.groupby(group).agg(
        events=("actual", "size"), predicted=("predicted", "mean"), actual=("actual", "mean")
    )


def error_drop(
    rule: np.ndarray, model: np.ndarray, started_at: pd.Series, rounds: int = 2000
) -> tuple[float, float, float]:
    """The average error of the rule minus that of the model, with the 95% range.

    We draw full days. One month does not have enough weeks.
    """
    drop = pd.Series(rule - model)
    days = drop.groupby(started_at.dt.date.to_numpy()).agg(["sum", "size"]).to_numpy()
    random = np.random.default_rng(0)
    drawn = days[random.integers(len(days), size=(rounds, len(days)))].sum(axis=1)
    low, high = np.percentile(drawn[:, 0] / drawn[:, 1], [2.5, 97.5])
    return float(drop.mean()), float(low), float(high)
