"""The trained model on disk: one file with the models, and one file with facts about them."""

import json
from dataclasses import dataclass
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from subway_delays.db import PROJECT_ROOT
from subway_delays.models import SimpleRule, TextModel
from subway_delays.training_table import add_inputs

FOLDER = PROJECT_ROOT / "models" / "long_delay"
MODEL_FILE = "model.joblib"
INFO_FILE = "info.json"


@dataclass
class SavedModel:
    model: TextModel
    rule: SimpleRule
    statuses: list[str]  # all values of "status" in the past events, the most frequent first
    info: dict

    def save(self, folder: Path = FOLDER) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        partial = folder / f"{MODEL_FILE}.partial"
        joblib.dump((self.model, self.rule, self.statuses), partial, compress=3)
        partial.replace(folder / MODEL_FILE)
        (folder / INFO_FILE).write_text(json.dumps(self.info, indent=2) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, folder: Path = FOLDER) -> "SavedModel":
        """Only load a file that you made yourself. A joblib file can run code."""
        if not (folder / MODEL_FILE).exists():
            raise SystemExit("There is no model. Run: uv run python -m subway_delays.train_model")
        info = json.loads((folder / INFO_FILE).read_text(encoding="utf-8"))
        return cls(*joblib.load(folder / MODEL_FILE), info)

    def past_status(self, statuses: list[str]) -> str:
        """Write the alert types in the same order as the history, or the model does not know them."""
        wanted = set(statuses)
        for status in self.statuses:
            if set(status.split(" | ")) == wanted:
                return status
        return " | ".join(sorted(wanted))

    def predict(self, events: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, pd.DataFrame]:
        """Give the chance of a long delay, the simple rule, and the inputs that they used.

        events has these columns: started_at (New York time), routes, statuses, text, recent_events.
        """
        table = events.assign(status=events["statuses"].map(self.past_status)).drop(columns="statuses")
        table = add_inputs(table)
        return self.model.predict(table), self.rule.predict(table), table
