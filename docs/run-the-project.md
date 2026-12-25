# Run the project

This guide has every command, in order. The commands are for PowerShell on Windows. On macOS or Linux, use `cp` in place of `Copy-Item`. The other commands are the same.

## Start

You need Git, uv and Docker Desktop. Docker Desktop must be open. Run these commands in the main folder of the project.

```powershell
Copy-Item .env.example .env      # first time only
uv sync
docker compose up -d --build --wait
uv run pytest
```

All tests must pass.

## Live recorder

The recorder reads nine MTA feeds once each minute: the subway alerts and eight train feeds. It downloads about 350 MB each day.

```powershell
docker compose logs --tail 5 recorder      # what it does now
uv run python -m subway_delays.gaps        # gaps in the last 7 days
```

| Table | One row for each |
| --- | --- |
| `alert_versions` | Version of an alert, with the time when we first saw it |
| `train_stops` | Stop of each train, with the arrival time if we saw it |
| `feed_polls` | Request to a feed, good or failed |

**Limits**

- The PC must be on and awake. The recorder cannot get back the data that it missed.
- The MTA does not change the alert feed when there is no news, sometimes for an hour. The gap check does not count this as a gap.
- One request each minute can miss a short stop. Then `arrived_at` is empty.
- The recorder does not keep the MTA's predicted arrival times.

## Alert history

This command downloads the MTA alert history (about 76 MB), loads it into the database and compares the counts with the data check. It takes a few minutes. You can run it again at any time: it replaces the old rows and does not change the recorder tables.

```powershell
uv run python -m subway_delays.history
```

| Name | One row for each |
| --- | --- |
| `alert_history` | Alert that the MTA published since April 2020 |
| `alert_events` | Event, with its start, its end and the minutes between them |

[alert-history.md](alert-history.md) explains the SQL.

## End time check

A text rule finds the end of each event. A person reads 100 random events to test it. The page does not show the answer of the rule, so the reading is independent.

```powershell
uv run python -m subway_delays.end_check          # read the events
uv run python -m subway_delays.end_check score    # compare with the rule
```

The answers are in `checks/end_times.csv`. The check passes if at least 95 of 100 are the same. It covers only events for which the rule found an end.

## Extra wait

These commands measure how much longer riders wait during a problem than on a normal day. The data is the train stop times from [subwaydata.nyc](https://subwaydata.nyc/), September 1 to November 29, 2026 (115 MB to download).

```powershell
uv run python -m subway_delays.train_files                  # download the train times
docker compose -f spark/compose.yaml run --rm --build job   # calculate the waits with Spark
uv run python -m subway_delays.wait_check                   # measure each event and do the check
```

Spark runs in its own container with a limit of 2 GB of memory. It does not change the recorder or the database. This much data does not need Spark. We use it to learn distributed systems.

[extra-wait.md](extra-wait.md) explains the Spark code and the result.

The Spark tests run in the Spark container:

```powershell
docker compose -f spark/compose.yaml run --rm job pytest -p no:cacheprovider tests/test_extra_wait.py
```

## First models

These commands compare the models with the simple rule: the past rate of long delays for the same cause and line. The models use only the first alert.

```powershell
uv run python -m subway_delays.compare          # score 2025, to choose settings
uv run python -m subway_delays.compare --test   # score 2026, one time at the end
```

This command tests if the first alert can predict the extra wait. It cannot do this better than a simple rule, so we use the extra wait only to measure impact.

```powershell
uv run python -m subway_delays.wait_model --test
```

[first-models.md](first-models.md) explains the models and the scores. On 2026 events, the AUC is 0.844 for the best model and 0.804 for the simple rule.

## Similar events and route advice

A person scored 50 examples. The summaries (25 of 50 good) and the route advice (32 of 50 good) did not pass the limit of 80%. So the app does not show them. The code stays here as a record of the test.

The app shows a list of similar past events. It finds them by meaning, with pgvector. In the scoring, this search did not beat a keyword search (21 against 24, and 5 equal). The notes explain the result.

First add a free Gemini key to `.env`. Make it at <https://aistudio.google.com/apikey>.

```powershell
uv run python -m subway_delays.similar build            # make the vectors, about 10 minutes
uv run python -m subway_delays.route_data               # download the timetable and the trips
uv run python -m subway_delays.examples_check prepare   # make 50 examples with summaries
uv run python -m subway_delays.examples_check           # score the examples by hand
uv run python -m subway_delays.examples_check score     # show the result
```

Search for one text, and give the lines after it:

```powershell
uv run python -m subway_delays.similar "Uptown A trains are delayed due to a signal problem" A
```

[similar-events.md](similar-events.md) explains the search and the summaries. [route-advice.md](route-advice.md) explains the route advice.

## Charts of the README

```powershell
uv run python -m subway_delays.figures
```

This draws the charts in `docs/images/` again, from the database and the 2026 test.

## Live service and web app

First train the model and save it. This takes about one minute.

```powershell
uv run python -m subway_delays.train_model
```

Then start the service and the web app. These commands do not change the recorder.

```powershell
docker compose --env-file .env -f app/compose.yaml up -d --build --wait
```

- Web app: <http://localhost:8501>
- Service: <http://localhost:8000/docs>

The app shows the chance of a long delay for each current problem, and the list of similar past events. The page "Model and system" shows the scores and the state of the live system.

[web-app.md](web-app.md) explains how it works.

## Stop

```powershell
docker compose --env-file .env -f app/compose.yaml stop   # the service and the web app
docker compose stop                                       # the recorder and the database
```

This keeps the data. **`docker compose down -v` deletes the database and all its data.**

## Files

| File | Purpose |
| --- | --- |
| `pyproject.toml`, `uv.lock` | Python packages and their exact versions |
| `compose.yaml`, `Dockerfile` | PostgreSQL 18 with pgvector, and the recorder, in Docker |
| `.env.example` | Example settings. Your own copy is `.env`. |
| `db/init/` | SQL that runs once, when the database is new |
| `src/subway_delays/` | Project code |
| `checks/` | Answers from checks by a person |
| `spark/` | The Spark container and its settings |
| `app/` | The containers for the service and the web app |
| `.streamlit/` | Settings of the web app |
| `models/` | The saved models and the MLflow runs. Git ignores this folder. |
| `docs/` | Notes about each part, and the charts |
| `.github/workflows/` | The tests that GitHub runs after each push |
| `tests/` | Tests |

The database password is set on the first start. A later change in `.env` does not change it in the database.
