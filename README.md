# Subway delays

When a New York subway problem starts, will it cause a long delay, and what should riders do?

This project is at step 3 of 10: the alert history in SQL.

## Start

You need Git, uv and Docker Desktop. Docker Desktop must be open. Run these commands in PowerShell, in this folder.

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

[docs/alert-history.md](docs/alert-history.md) explains the SQL.

## Stop

```powershell
docker compose stop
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
| `docs/` | Notes about the SQL |
| `tests/` | Tests |

The database password is set on the first start. A later change in `.env` does not change it in the database.
