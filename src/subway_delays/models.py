"""The simple rule and the first models. docs/first-models.md explains them.

Each function gets two tables:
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


def simple_rule(past: pd.DataFrame, new: pd.DataFrame) -> np.ndarray:
    """The past rate of long delays for the same cause and line."""
    cause_rate = past.groupby("cause")[LABEL].mean()
    expected = new["cause"].map(cause_rate).fillna(past[LABEL].mean()).to_numpy()

    pairs = past.groupby(["cause", "line"])[LABEL].agg(["sum", "size"])
    # A pair that is not in the past events gets 0 and 0, so it uses the rate of the cause.
    found = pairs.reindex(pd.MultiIndex.from_frame(new[["cause", "line"]]), fill_value=0)
    long_delays, events = found["sum"].to_numpy(), found["size"].to_numpy()
    return (long_delays + SMOOTHING * expected) / (events + SMOOTHING)


def table_inputs(past: pd.DataFrame, new: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Choose the input columns. Both tables use the same category list, from the past events."""
    past_inputs = past[NUMBERS + CATEGORIES].copy()
    new_inputs = new[NUMBERS + CATEGORIES].copy()
    for name in CATEGORIES:
        kind = pd.CategoricalDtype(sorted(past[name].unique()))
        past_inputs[name] = past[name].astype(kind)
        # A value that is not in the past events becomes empty. LightGBM accepts empty values.
        new_inputs[name] = new[name].where(new[name].isin(kind.categories)).astype(kind)
    return past_inputs, new_inputs


def text_inputs(past: pd.DataFrame, new: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Change the alert text to numbers. Learn the words from the past events only."""
    # Count single words and pairs of words. A word that is rare in other alerts gets a high number.
    words = TfidfVectorizer(ngram_range=(1, 2), min_df=MIN_ALERTS, sublinear_tf=True)
    past_words = words.fit_transform(past["text"])
    # Thousands of word columns become a few columns.
    size = min(TEXT_COLUMNS, past_words.shape[1] - 1)
    reduce = TruncatedSVD(size, random_state=0)
    names = [f"text_{number}" for number in range(size)]
    past_text = pd.DataFrame(reduce.fit_transform(past_words), past.index, names)
    new_text = pd.DataFrame(reduce.transform(words.transform(new["text"])), new.index, names)
    return past_text, new_text


def train_and_predict(
    past_inputs: pd.DataFrame, answers: pd.Series, new_inputs: pd.DataFrame
) -> np.ndarray:
    model = lgb.LGBMClassifier(**SETTINGS).fit(past_inputs, answers)
    return model.predict_proba(new_inputs)[:, 1]  # column 1 is the chance of True


def table_model(past: pd.DataFrame, new: pd.DataFrame) -> np.ndarray:
    """LightGBM on the table columns, without the text."""
    past_inputs, new_inputs = table_inputs(past, new)
    return train_and_predict(past_inputs, past[LABEL], new_inputs)


def text_model(past: pd.DataFrame, new: pd.DataFrame) -> np.ndarray:
    """LightGBM on the table columns and the alert text."""
    past_table, new_table = table_inputs(past, new)
    past_text, new_text = text_inputs(past, new)
    return train_and_predict(
        past_table.join(past_text), past[LABEL], new_table.join(new_text)
    )


# compare.py scores each model in this list against the simple rule.
MODELS = {
    "Table model": table_model,
    "Table and text model": text_model,
}
