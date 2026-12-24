# Subway delays

When a New York subway problem starts, will it cause a long delay, and what should riders do?

This project is at step 1 of 10: the project settings and the database.

## Start

You need Git, uv and Docker Desktop. Docker Desktop must be open. Run these commands in PowerShell, in this folder.

```powershell
Copy-Item .env.example .env      # first time only
uv sync
docker compose up -d --wait
uv run pytest
```

The last line must show `1 passed`.

## Stop

```powershell
docker compose stop
```

This keeps the data. **`docker compose down -v` deletes the database and all its data.**

## Files

| File | Purpose |
| --- | --- |
| `pyproject.toml`, `uv.lock` | Python packages and their exact versions |
| `compose.yaml` | PostgreSQL 18 with pgvector, in Docker |
| `.env.example` | Example settings. Your own copy is `.env`. |
| `db/init/` | SQL that runs once, when the database is new |
| `src/subway_delays/` | Project code |
| `tests/` | Tests |

The database password is set on the first start. A later change in `.env` does not change it in the database.
