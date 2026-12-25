"""Train the model for the live service, and record the run in MLflow.

1. Learn from the events before 2026 and score 2026. This is the test of step 6 again. It chooses nothing.
2. Learn from all events with the same settings, and save this model for the service.

Look at the runs:  uv run mlflow ui --backend-store-uri sqlite:///models/mlflow.db
"""

import os
from datetime import UTC, datetime

os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")  # MLflow sends no usage data.
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

import mlflow
import pandas as pd

from subway_delays.compare import TEST_YEAR
from subway_delays.db import PROJECT_ROOT, connect
from subway_delays.models import MIN_ALERTS, SETTINGS, SMOOTHING, TEXT_COLUMNS, SimpleRule, TextModel
from subway_delays.saved_model import FOLDER, SavedModel
from subway_delays.scoring import auc_gain, chance_check, score
from subway_delays.training_table import LABEL, load_table, split

TRACKING = f"sqlite:///{(PROJECT_ROOT / 'models' / 'mlflow.db').as_posix()}"
RUN_FILES = (PROJECT_ROOT / "models" / "mlflow_files").as_uri()
EXPERIMENT = "long-delay"


def test_scores(table: pd.DataFrame, year: int = TEST_YEAR) -> dict:
    past, new = split(table, year)
    actual = new[LABEL].to_numpy(dtype=bool)
    inputs = new.drop(columns=LABEL)
    rule, model = SimpleRule(past).predict(inputs), TextModel(past).predict(inputs)
    gain, low, high = auc_gain(actual, rule, model, new["started_at"])
    return {
        "year": year,
        "events": len(new),
        "long_share": float(actual.mean()),
        "rule": {name: float(value) for name, value in score(actual, rule).items()},
        "model": {name: float(value) for name, value in score(actual, model).items()},
        "auc_gain": [gain, low, high],
        "chance_check": chance_check(actual, model).to_dict("records"),
    }


def train(table: pd.DataFrame, scores: dict) -> SavedModel:
    now = datetime.now(UTC)
    info = {
        "version": f"{now:%Y%m%d-%H%M%S}",
        "trained_at": now.isoformat(timespec="seconds"),
        "events": len(table),
        "first_event": table["started_at"].min().isoformat(),
        "last_event": table["started_at"].max().isoformat(),
        "long_share": float(table[LABEL].mean()),
        "test": scores,
    }
    statuses = table["status"].value_counts().index.tolist()
    return SavedModel(TextModel(table), SimpleRule(table), statuses, info)


def record(saved: SavedModel) -> None:
    """Keep the settings, the scores and the files of this run."""
    mlflow.set_tracking_uri(TRACKING)
    if mlflow.get_experiment_by_name(EXPERIMENT) is None:
        mlflow.create_experiment(EXPERIMENT, artifact_location=RUN_FILES)
    mlflow.set_experiment(EXPERIMENT)
    test = saved.info["test"]
    with mlflow.start_run(run_name=saved.info["version"]):
        mlflow.log_params(SETTINGS)
        mlflow.log_params(
            {"smoothing": SMOOTHING, "text_columns": TEXT_COLUMNS, "min_alerts": MIN_ALERTS}
        )
        mlflow.log_params({name: saved.info[name] for name in ("events", "first_event", "last_event")})
        for method in ("rule", "model"):
            for name, value in test[method].items():
                name = name.lower().replace("%", "").replace(" ", "_")
                mlflow.log_metric(f"{method}_{name}", value)
        for name, value in zip(("gain", "gain_low", "gain_high"), test["auc_gain"], strict=True):
            mlflow.log_metric(f"auc_{name}", value)
        mlflow.log_artifacts(str(FOLDER))


def main() -> None:
    (PROJECT_ROOT / "models").mkdir(exist_ok=True)
    with connect() as conn:
        table = load_table(conn)
    print(f"Learn from the events before {TEST_YEAR} and score {TEST_YEAR}.", flush=True)
    scores = test_scores(table)
    gain, low, high = scores["auc_gain"]
    print(f"AUC: simple rule {scores['rule']['AUC']:.3f}, model {scores['model']['AUC']:.3f}")
    print(f"Gain: {gain:+.3f} (95% range {low:+.3f} to {high:+.3f})")

    print(f"Learn from all {len(table):,} events.", flush=True)
    saved = train(table, scores)
    saved.save()
    record(saved)
    print(f"Saved model {saved.info['version']} in {FOLDER}")


if __name__ == "__main__":
    main()
