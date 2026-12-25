"""Download the train stop times from subwaydata.nyc, one file for each day.

Each archive has two CSV files: the trips, and the stops of each trip. We save both again
as .csv.gz, because Spark cannot open a .tar.xz archive.
"""

import argparse
import gzip
import io
import shutil
import tarfile
from datetime import date, timedelta
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

from subway_delays.db import PROJECT_ROOT

URL = "https://subwaydata.nyc/data/subwaydatanyc_{day}_csv.tar.xz"
FOLDER = PROJECT_ROOT / "data" / "train_times"
# The first three months: the newest days that the alert history also covers.
FIRST_DAY = date(2026, 9, 1)
LAST_DAY = date(2026, 11, 29)
TABLES = ("trips", "stop_times")


def day_path(folder: Path, table: str, day: date) -> Path:
    """Spark reads the folder name "day=2026-09-01" as a column with the name "day"."""
    return folder / table / f"day={day}" / f"{table}.csv.gz"


def unpack(archive: bytes, day: date, folder: Path) -> None:
    """Save the two CSV files of one day. A file gets its final name only when it is complete."""
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:xz") as tar:
        for table in TABLES:
            source = tar.extractfile(f"subwaydatanyc_{day}_{table}.csv")
            path = day_path(folder, table, day)
            path.parent.mkdir(parents=True, exist_ok=True)
            partial = path.with_name(f"_{path.name}.partial")  # Spark ignores names with "_"
            with source, gzip.open(partial, "wb", compresslevel=6) as target:
                shutil.copyfileobj(source, target)
            partial.replace(path)


def download(first: date, last: date, folder: Path = FOLDER) -> tuple[int, int]:
    """Download the days that we do not have. Return the number of new days and their bytes."""
    session = requests.Session()
    retry = Retry(total=5, backoff_factor=2, status_forcelist=[429, 500, 502, 503, 504])
    session.mount("https://", HTTPAdapter(max_retries=retry))
    new_days = size = 0
    for number in range((last - first).days + 1):
        day = first + timedelta(days=number)
        if all(day_path(folder, table, day).exists() for table in TABLES):
            continue
        response = session.get(URL.format(day=day), timeout=120)
        response.raise_for_status()
        unpack(response.content, day, folder)
        new_days += 1
        size += len(response.content)
        print(f"{day}  {len(response.content) / 1e6:.1f} MB", flush=True)
    return new_days, size


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", nargs="?", type=date.fromisoformat, default=FIRST_DAY)
    parser.add_argument("last", nargs="?", type=date.fromisoformat, default=LAST_DAY)
    args = parser.parse_args()
    new_days, size = download(args.first, args.last)
    print(f"Downloaded {new_days} new days ({size / 1e6:.0f} MB) into {FOLDER}")


if __name__ == "__main__":
    main()
