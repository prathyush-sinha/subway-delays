"""Download the data for the route advice: the MTA timetable, the stations and the usual trips.

Run:  uv run python -m subway_delays.route_data
"""

from pathlib import Path

import requests

from subway_delays.db import PROJECT_ROOT

FOLDER = PROJECT_ROOT / "data" / "routes"
TIMETABLE = "gtfs_subway.zip"
STATIONS = "stations.csv"
TRIPS = "trips.csv"
SOURCES = {
    # The normal timetable. It does not have the planned work of this week.
    TIMETABLE: ("https://rrgtfsfeeds.s3.amazonaws.com/gtfs_subway.zip", {}),
    # A station complex is one or more stations that riders can walk between.
    STATIONS: (
        "https://data.ny.gov/resource/5f5g-n3cz.csv",
        {"$select": "complex_id,stop_name,gtfs_stop_ids", "$limit": "10000"},
    ),
    # The MTA estimate of the trips between stations, for one normal hour.
    TRIPS: (
        "https://data.ny.gov/resource/28vm-gjqr.csv",
        {
            "$select": "origin_station_complex_id AS origin,"
            "destination_station_complex_id AS destination,estimated_average_ridership AS riders",
            "$where": "month = 10 AND day_of_week = 'Wednesday' AND hour_of_day = 8",
            "$limit": "1000000",
        },
    ),
}


def download(folder: Path = FOLDER) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, (url, params) in SOURCES.items():
        response = requests.get(url, params=params, timeout=300)
        response.raise_for_status()
        partial = folder / f"{name}.partial"
        partial.write_bytes(response.content)
        partial.replace(folder / name)
        print(f"{name}  {len(response.content) / 1e6:.1f} MB", flush=True)


if __name__ == "__main__":
    download()
