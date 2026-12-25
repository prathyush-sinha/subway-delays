# Will this subway delay be a long one?

[![Tests](https://github.com/prathyush-sinha/subway-delays/actions/workflows/tests.yml/badge.svg)](https://github.com/prathyush-sinha/subway-delays/actions/workflows/tests.yml)

When a problem starts on the New York subway, the first alert does not say how long it will last. This project reads that first alert and gives the chance that the problem lasts **more than 30 minutes**. It learned from 79,029 real events, and it runs on the live MTA feed.

**Result:** on 14,751 events from 2026 that the model did not learn from, it ranks long delays better than a strong simple rule (AUC **0.844** against 0.804).

<img src="docs/images/app.png" alt="The web app shows an F train problem with a 76% chance of a long delay, and similar past events" width="620">

## Why it matters

- **Long delays cost riders time.** During a long delay, the longest wait for a train is about **10 minutes** more than at the same time on normal days (95% range 8.2 to 11.7, from 715 events).
- **Staff cannot look at every problem first.** Of the 10% of events with the highest chance, **77%** are long delays. With the simple rule it is 69%. In 2026, that is about 124 more long delays found in the same number of events.

## Results

![Left: 77% of the events that the model ranks highest are long delays, against 69% for the simple rule and 24% for a random choice. Right: the predicted chances are near the actual shares.](docs/images/results.png)

| Method, on 2026 events | AUC | Average precision | Brier (lower is better) | Top 10% correct |
| --- | --- | --- | --- | --- |
| Simple rule: past share for the same cause and line | 0.804 | 0.586 | 0.132 | 69% |
| LightGBM on table data | 0.821 | 0.613 | 0.129 | 72% |
| **LightGBM on table data and alert text** | **0.844** | **0.660** | **0.123** | **77%** |

The AUC gain over the simple rule is 0.040 (95% range 0.034 to 0.046). The chances are also honest: in ten equal groups of events, the predicted and the actual share differ by less than 5 percentage points.

**The cause explains most of the difference.** A signal problem is often long. A door problem almost never is. This is why the simple rule is hard to beat.

<img src="docs/images/causes.png" alt="Share of long delays for each cause: signal 67%, switch 63%, medical 12%, door 2%" width="620">

## How it works

```mermaid
flowchart LR
    A[MTA alert history<br>311,864 alerts since 2020] --> D[(PostgreSQL<br>and pgvector)]
    B[MTA live feeds<br>one request each minute] --> R[Recorder] --> D
    D --> M[LightGBM model<br>tracked in MLflow] --> S
    D --> S[FastAPI service] --> W[Streamlit web app]
    T[Train stop times<br>about 20 million] --> P[Spark] --> E[Extra wait of riders]
```

| Part | Tools |
| --- | --- |
| Data and SQL | PostgreSQL 18, window functions, materialized views |
| Models | LightGBM, scikit-learn, TF-IDF and SVD for the alert text |
| Search by meaning | MiniLM embeddings, pgvector |
| Big data | Spark (PySpark) |
| MLOps | MLflow, FastAPI, Docker, pytest, GitHub Actions |
| Web app | Streamlit |

## Choices that make the result fair

- **No information from the future.** The model uses only what is known at the first alert.
- **Split by time.** Settings come from 2025 events. The final test uses 2026 events.
- **A strong simple rule.** Each model must be better than it, by more than chance.
- **A person checked the labels.** A text rule finds the end of each event. In a blind reading of 100 events, 96 had the same end.
- **Same inputs for training and live use.** The live feed writes alerts in a different format from the history. The project corrects this, and a test compares both paths.

## What did not work

Each part had a limit that was set before the test. These parts did not pass, so the app does not show them.

| Idea | Result | What we learned |
| --- | --- | --- |
| Predict the extra wait in minutes | 0.02 minutes better than a simple average for the cause | The first alert says little about the wait. We use it only to measure impact. |
| Summaries by an LLM | 25 of 50 good (limit 80%) | The instructions made the LLM say "not very similar" too often. |
| Route advice | 32 of 50 good (limit 80%) | It avoided the full line, not only the place of the problem. |

The search for similar events also did not beat a keyword search (21 against 24 of 50, and 5 equal). The two were almost equal, so the app uses the search by meaning.

## Limits

- The scores cover only events that got a "fixed" alert. About 8.5% of the 2025 and 2026 events did not.
- A delay ends when the MTA reports the fix. Trains can still be late after that.
- An early data check used the 2026 events one time, with a similar model. The live events are the cleanest test, and that test is not done yet.
- Spark is not necessary for this amount of data. It is here to practice distributed processing.

## Run it

You need Git, [uv](https://docs.astral.sh/uv/) and Docker. Clone this repository, open its folder, and run:

```bash
cp .env.example .env
uv sync
docker compose up -d --build --wait                  # database and live recorder
uv run pytest
uv run python -m subway_delays.history               # load the alert history (76 MB)
uv run python -m subway_delays.compare --test        # get the scores in this README
```

[Run the project](docs/run-the-project.md) has all commands, also for Spark, the live service and the web app.

## Find your way

| Folder | Content |
| --- | --- |
| [`src/subway_delays/`](src/subway_delays) | All code. Start with [`training_table.py`](src/subway_delays/training_table.py), [`models.py`](src/subway_delays/models.py) and [`compare.py`](src/subway_delays/compare.py). |
| [`docs/`](docs/README.md) | A note for each step, with its check and its result |
| [`tests/`](tests) | Tests of the data, the models and the live system |
| [`app/`](app), [`spark/`](spark) | Containers for the web app and for Spark |
| [`checks/`](checks) | Answers from the checks by a person |

## Status

The model and the web app work on one computer. A [live test](docs/live-score.md) scores new predictions until January 22, 2027. Its limit was set before the first score. Next: put a demo online.

## Data and credits

Alerts and live feeds are from the [MTA](https://www.mta.info/developers) and [data.ny.gov](https://data.ny.gov/d/7kct-peq7). Train stop times are from [subwaydata.nyc](https://subwaydata.nyc/). This is not an MTA app, and the MTA does not support or approve it. The data can have errors.

Built with help from Claude, an AI assistant. The code has an [MIT license](LICENSE).
