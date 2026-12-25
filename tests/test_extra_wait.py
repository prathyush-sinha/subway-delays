"""These tests need Spark, so they run in the Spark container. On the PC, pytest skips them."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("pyspark")
from pyspark.sql import SparkSession

from subway_delays import extra_wait as job

NEW_YORK = ZoneInfo("America/New_York")


@pytest.fixture(scope="module")
def spark():
    session = (
        SparkSession.builder.master("local[2]")
        .config("spark.sql.shuffle.partitions", 2)
        .config("spark.sql.session.timeZone", "America/New_York")
        .config("spark.ui.enabled", False)
        .getOrCreate()
    )
    yield session
    session.stop()


def test_find_trains_removes_last_stops_and_forecasts(spark):
    trips = spark.createDataFrame(
        [("2026-09-01", "t1", "6X", 0)], "day string, trip_uid string, route_id string, direction_id int"
    )
    stops = spark.createDataFrame(
        [
            ("2026-09-01", "t1", "a", 1000, 1010),
            ("2026-09-01", "t1", "b", 2000, 1100),  # left the feed 15 minutes before this stop
            ("2026-09-01", "t1", "c", None, 3000),  # last stop
            ("2026-09-01", "t1", "d", 4000, None),  # no proof that the train passed
        ],
        "day string, trip_uid string, stop_id string, departure_time long, marked_past long",
    )
    assert [tuple(row) for row in job.find_trains(trips, stops).collect()] == [("6", 0, "a", 1000)]


def test_station_waits_until_the_next_train(spark):
    trains = spark.createDataFrame(
        [("A", 0, "x", 0), ("A", 0, "x", 600), ("A", 0, "x", 700), ("A", 0, "x", 10_000)],
        "route string, direction int, stop_id string, leaves long",
    )
    found = {row["time"]: row["wait"] for row in job.station_waits(trains).collect()}
    assert (found[300], found[600]) == (300, 0)  # a train at 600 is still in time for a rider at 600
    assert found[900] == job.MAX_WAIT  # the real wait is 9,100 seconds
    assert found[9900] == 100
    assert len(found) == 33


def test_unusual_stations_are_removed(spark):
    monday = datetime(2026, 9, 14, 6, tzinfo=NEW_YORK)
    rows = [("A", 0, "usual", int(monday.timestamp()) + i * 600) for i in range(60)]
    rows += [("A", 0, "reroute", int(monday.timestamp()) + i * 600) for i in range(10)]
    trains = spark.createDataFrame(rows, "route string, direction int, stop_id string, leaves long")
    kept = job.keep_usual_stations(trains).collect()
    assert {row["stop_id"] for row in kept} == {"usual"}
    assert len(kept) == 60


def test_extra_is_the_wait_minus_the_normal_wait(spark):
    """Monday to Friday at 08:00: four normal days and one bad day."""
    rows = []
    for number, minutes in enumerate([5, 5, 6, 5, 45]):
        local = datetime.combine(date(2026, 9, 14) + timedelta(days=number), datetime.min.time())
        time = int(local.replace(hour=8, tzinfo=NEW_YORK).timestamp())
        rows += [("A", 0, str(stop), time, minutes * 60) for stop in range(5)]
        rows += [("B", 0, str(stop), time, minutes * 60) for stop in range(4)]  # too few stations
    waits = spark.createDataFrame(
        rows, "route string, direction int, stop_id string, time long, wait long"
    )
    result = job.add_extra(job.line_waits(waits)).orderBy("time").collect()
    assert {row["route"] for row in result} == {"A"}
    assert [row["extra_minutes"] for row in result] == [0, 0, 1, 0, 40]
