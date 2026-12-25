"""Download the MTA alert history for the subway and load it into the database."""

import csv
from importlib.resources import files
from pathlib import Path

import psycopg
import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

from subway_delays.db import PROJECT_ROOT, connect

URL = "https://data.ny.gov/resource/7kct-peq7"
SUBWAY = "agency = 'NYCT Subway'"
COLUMNS = [
    "alert_id",
    "event_id",
    "update_number",
    "date",  # New York local time, with no time zone
    "status_label",
    "affected",
    "header",
    "description",
]
MAX_ROWS = 5_000_000  # The API sends only 1,000 rows if we give no limit.
# The data check of 2026-12-24 found these numbers. Its last alert is in DATA_CHECK_END.
DATA_CHECK_END = "2026-11-29 18:55 America/New_York"
DATA_CHECK = {"alerts": 311_864, "events": 124_177, "usable events": 79_029}
CSV_PATH = PROJECT_ROOT / "data" / "alert_history.csv"


def open_session() -> requests.Session:
    """The MTA site is slow at times, so try a request again before we stop."""
    session = requests.Session()
    retry = Retry(total=3, backoff_factor=2, status_forcelist=[429, 500, 502, 503, 504])
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def count_online() -> tuple[int, int]:
    """Ask the API for the number of subway alerts and events."""
    params = {
        "$select": "count(*) AS alerts, count(DISTINCT event_id) AS events",
        "$where": SUBWAY,
    }
    response = open_session().get(f"{URL}.json", params=params, timeout=60)
    response.raise_for_status()
    row = response.json()[0]
    return int(row["alerts"]), int(row["events"])


def count_file(path: Path) -> tuple[int, int]:
    """Count the alerts and events in a CSV file. One alert can use several lines of text."""
    alerts = 0
    events = set()
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames != COLUMNS:
            raise ValueError(f"The file has unexpected columns: {reader.fieldnames}")
        for row in reader:
            alerts += 1
            events.add(row["event_id"])
    return alerts, len(events)


def download(path: Path = CSV_PATH) -> tuple[int, int]:
    """Save the full history. An old file stays in place until the new file is complete."""
    expected = count_online()
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".partial")
    params = {
        "$select": ",".join(COLUMNS),
        "$where": SUBWAY,
        "$order": "alert_id",
        "$limit": MAX_ROWS,
    }
    with open_session().get(f"{URL}.csv", params=params, stream=True, timeout=300) as response:
        response.raise_for_status()
        with partial.open("wb") as file:
            for chunk in response.iter_content(chunk_size=1 << 20):
                file.write(chunk)

    found = count_file(partial)
    if found != expected:
        raise RuntimeError(f"The file has {found} alerts and events. The MTA has {expected}.")
    partial.replace(path)
    return found


def run_sql(conn: psycopg.Connection, name: str) -> None:
    conn.execute(files("subway_delays").joinpath(name).read_text(encoding="utf-8"))


def load(conn: psycopg.Connection, path: Path = CSV_PATH) -> None:
    """Load the CSV file. If a step fails, the database keeps its old rows."""
    with conn.transaction():
        run_sql(conn, "history_tables.sql")
        # A temporary table has the same columns as the file. Only this connection can see it.
        conn.execute(
            """
            CREATE TEMPORARY TABLE alert_history_csv (
                alert_id bigint, event_id bigint, update_number integer, date timestamp,
                status_label text, affected text, header text, description text
            )
            """
        )
        copy_sql = "COPY alert_history_csv FROM STDIN (FORMAT csv, HEADER match)"
        with path.open("rb") as file, conn.cursor().copy(copy_sql) as copy:
            while chunk := file.read(1 << 20):
                copy.write(chunk)
        run_sql(conn, "history_load.sql")
        conn.execute("DROP TABLE alert_history_csv")
        run_sql(conn, "alert_state.sql")
        run_sql(conn, "history_events.sql")
        conn.execute("ANALYZE alert_history")
        conn.execute("ANALYZE alert_events")


def count_database(conn: psycopg.Connection, end: str = DATA_CHECK_END) -> dict[str, int]:
    """Count the rows up to a time, so new data does not change the comparison."""
    row = conn.execute(
        """
        SELECT
            (SELECT count(*) FROM alert_history WHERE published_at <= %(end)s::timestamptz),
            count(*),
            count(*) FILTER (WHERE is_usable AND fixed_at <= %(end)s::timestamptz)
        FROM alert_events
        WHERE started_at <= %(end)s::timestamptz
        """,
        {"end": end},
    ).fetchone()
    return dict(zip(DATA_CHECK, row))


def main() -> None:
    print("Downloading the subway alert history. This can take a few minutes.")
    alerts, events = download()
    size = CSV_PATH.stat().st_size / 1_000_000
    print(f"Saved {alerts:,} alerts for {events:,} events ({size:.0f} MB) in {CSV_PATH}")

    print("Loading the file into the database.")
    with connect() as conn:
        load(conn)
        found = count_database(conn)

    print(f"\nCounts up to {DATA_CHECK_END}:")
    for name, expected in DATA_CHECK.items():
        print(f"{name:14} {found[name]:>8,}   data check: {expected:>8,}")
    print("\nPASSED: the counts match." if found == DATA_CHECK else "\nNOT PASSED: the counts differ.")


if __name__ == "__main__":
    main()
