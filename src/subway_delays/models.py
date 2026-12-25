"""The simple rule and the first models. docs/first-models.md explains them.

Each class learns from past events and keeps what it learned, so we can save it and use it later.
Each function below the classes gets two tables:
    past: events to learn from, with the column "long_delay" (True or False)
    new:  later events, without "long_delay"
It returns one number from 0 to 1 for each row of "new", in the same order: the chance of a long delay.
"""

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer

from subway_delays.training_table import LABEL

NUMBERS = ["line_count", "both_directions", "recent_events", "hour", "weekday", "month"]
CATEGORIES = ["cause", "line", "status"]
SMOOTHING = 30  # A cause and line with 30 past events counts half. The cause alone counts half.
TEXT_COLUMNS = 60
MIN_ALERTS = 30  # Ignore words that are in fewer alerts than this.
# We chose these settings on the 2025 events. Other settings gave almost the same scores.
SETTINGS = {
    "n_estimators": 150,
    "learning_rate": 0.05,
    "num_leaves": 31,
    "min_child_samples": 80,
    "colsample_bytree": 0.5,
    "subsample": 0.8,
    "subsample_freq": 1,
    "random_state": 0,
    "n_jobs": 2,
    "verbose": -1,
}


class SimpleRule:
    """The past rate of long delays for the same cause and line."""

    def __init__(self, past: pd.DataFrame) -> None:
        self.rate = past[LABEL].mean()
        self.cause_rate = past.groupby("cause")[LABEL].mean()
        self.pairs = past.groupby(["cause", "line"])[LABEL].agg(["sum", "size"])

    def predict(self, new: pd.DataFrame) -> np.ndarray:
        expected = new["cause"].map(self.cause_rate).fillna(self.rate).to_numpy()
        # A pair that is not in the past events gets 0 and 0, so it uses the rate of the cause.
        found = self.pairs.reindex(pd.MultiIndex.from_frame(new[["cause", "line"]]), fill_value=0)
        long_delays, events = found["sum"].to_numpy(), found["size"].to_numpy()
        return (long_delays + SMOOTHING * expected) / (events + SMOOTHING)


class TableColumns:
    """The input columns of the table. New events use the category list of the past events."""

    def __init__(self, past: pd.DataFrame) -> None:
        self.kinds = {name: pd.CategoricalDtype(sorted(past[name].unique())) for name in CATEGORIES}

    def __call__(self, events: pd.DataFrame) -> pd.DataFrame:
        inputs = events[NUMBERS + CATEGORIES].copy()
        for name, kind in self.kinds.items():
            # A value that is not in the past events becomes empty. LightGBM accepts empty values.
            inputs[name] = events[name].where(events[name].isin(kind.categories)).astype(kind)
        return inputs


class TextColumns:
    """Change the alert text to numbers. Learn the words from the past events only."""

    def __init__(self, past: pd.DataFrame) -> None:
        # Count single words and pairs of words. A word that is rare in other alerts gets a high number.
        self.words = TfidfVectorizer(ngram_range=(1, 2), min_df=MIN_ALERTS, sublinear_tf=True)
        past_words = self.words.fit_transform(past["text"])
        # Thousands of word columns become a few columns.
        size = min(TEXT_COLUMNS, past_words.shape[1] - 1)
        self.reduce = TruncatedSVD(size, random_state=0).fit(past_words)
        self.names = [f"text_{number}" for number in range(size)]

    def __call__(self, events: pd.DataFrame) -> pd.DataFrame:
        numbers = self.reduce.transform(self.words.transform(events["text"]))
        return pd.DataFrame(numbers, events.index, self.names)


class TextModel:
    """LightGBM on the table columns and the alert text. The live service uses this model."""

    def __init__(self, past: pd.DataFrame) -> None:
        self.table = TableColumns(past)
        self.text = TextColumns(past)
        self.trees = lgb.LGBMClassifier(**SETTINGS).fit(self._inputs(past), past[LABEL])

    def _inputs(self, events: pd.DataFrame) -> pd.DataFrame:
        return self.table(events).join(self.text(events))

    def predict(self, new: pd.DataFrame) -> np.ndarray:
        return self.trees.predict_proba(self._inputs(new))[:, 1]  # column 1 is the chance of True


def simple_rule(past: pd.DataFrame, new: pd.DataFrame) -> np.ndarray:
    return SimpleRule(past).predict(new)


def table_model(past: pd.DataFrame, new: pd.DataFrame) -> np.ndarray:
    """LightGBM on the table columns, without the text."""
    columns = TableColumns(past)
    trees = lgb.LGBMClassifier(**SETTINGS).fit(columns(past), past[LABEL])
    return trees.predict_proba(columns(new))[:, 1]


def text_model(past: pd.DataFrame, new: pd.DataFrame) -> np.ndarray:
    return TextModel(past).predict(new)


# compare.py scores each model in this list against the simple rule.
MODELS = {
    "Table model": table_model,
    "Table and text model": text_model,
}
