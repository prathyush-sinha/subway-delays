"""Spark job: turn train stop times into the extra wait on each line, every five minutes.

Run it in the Spark container. docs/extra-wait.md explains each step.
"""

from pathlib import Path

from pyspark.sql import Column, DataFrame, SparkSession, Window
from pyspark.sql import functions as F

DATA = Path("/data")
STEP = 5 * 60  # We ask "how long is the wait?" every five minutes. All times are in seconds.
MAX_WAIT = 90 * 60  # A longer wait counts as 90 minutes. The rider has left by then.
MAX_NORMAL = 30 * 60  # If the normal wait is longer, the line has almost no service.
VANISHED = 5 * 60
MIN_TRAINS = 50  # Trains on a normal weekday. Fewer means that the line does not usually stop here.
MIN_STATIONS = 5
# The trains run a different timetable on these days, so they are not part of "normal".
# Other holidays in the data have as many trains as a normal weekday.
HOLIDAYS = ["2026-09-07", "2026-11-26"]

LINE = ["route", "direction"]
STATION = [*LINE, "stop_id"]


def day_type(day: Column) -> Column:
    weekday = F.dayofweek(day)  # 1 is Sunday
    return (
        F.when(F.to_date(day).cast("string").isin(HOLIDAYS), "holiday")
        .when(weekday == 1, "sunday")
        .when(weekday == 7, "saturday")
        .otherwise("weekday")
    )


def find_trains(trips: DataFrame, stops: DataFrame) -> DataFrame:
    """One row for each train that left a station."""
    routes = trips.select(
        "day",
        "trip_uid",
        F.regexp_replace("route_id", "X$", "").alias("route"),  # 6X is the express 6
        F.col("direction_id").alias("direction"),
    )
    left = stops.where(
        # The last stop has no departure. Nobody waits there for this train.
        F.col("departure_time").isNotNull()
        # If a train leaves the feed before it reaches a stop, its time there is only a forecast.
        & (F.col("departure_time") <= F.col("marked_past") + VANISHED)
    )
    return left.join(routes, ["day", "trip_uid"]).select(
        *STATION, F.col("departure_time").alias("leaves")
    )


def keep_usual_stations(trains: DataFrame) -> DataFrame:
    """Remove the stations where a line stops only now and then, such as after a reroute."""
    day = F.to_date(F.timestamp_seconds("leaves"))
    weekdays = trains.withColumn("date", day).where(day_type(F.col("date")) == "weekday")
    day_count = weekdays.select(F.count_distinct("date").alias("days"))
    usual = (
        weekdays.groupBy(*STATION)
        .agg(F.count("*").alias("trains"))
        .crossJoin(day_count)
        .where(F.col("trains") / F.col("days") >= MIN_TRAINS)
        .select(*STATION)
    )
    return trains.join(F.broadcast(usual), STATION)


def station_waits(trains: DataFrame) -> DataFrame:
    """The wait for the next train, at each station, every five minutes."""
    in_order = Window.partitionBy(*STATION).orderBy("leaves")
    # A rider who comes after the previous train, up to now, takes this train.
    first = (F.floor(F.col("previous") / STEP) + 1) * STEP
    last = F.floor(F.col("leaves") / STEP) * STEP
    return (
        trains.withColumn("previous", F.lag("leaves").over(in_order))
        .where(first <= last)
        .withColumn("time", F.explode(F.sequence(first, last, F.lit(STEP).cast("long"))))
        .withColumn("wait", F.least(F.col("leaves") - F.col("time"), F.lit(MAX_WAIT)))
        .select(*STATION, "time", "wait")
    )


def line_waits(waits: DataFrame) -> DataFrame:
    """The wait at a bad spot of the line: nine of ten stations have a shorter wait."""
    return (
        waits.groupBy(*LINE, "time")
        .agg(F.count("*").alias("stations"), F.percentile("wait", 0.9).alias("wait"))
        .where(F.col("stations") >= MIN_STATIONS)
    )


def add_extra(waits: DataFrame) -> DataFrame:
    """Compare each wait with the normal wait: the median for this line, day type and clock time."""
    local = F.timestamp_seconds("time")
    waits = waits.withColumn("day_type", day_type(local)).withColumn(
        "clock", F.date_format(local, "HH:mm")
    )
    normal = waits.groupBy(*LINE, "day_type", "clock").agg(F.median("wait").alias("normal"))
    return waits.join(F.broadcast(normal), [*LINE, "day_type", "clock"]).select(
        *LINE,
        "time",
        "day_type",
        "stations",
        (F.col("wait") / 60).alias("wait_minutes"),
        (F.col("normal") / 60).alias("normal_minutes"),
        F.when(
            (F.col("normal") <= MAX_NORMAL) & (F.col("day_type") != "holiday"),
            (F.col("wait") - F.col("normal")) / 60,
        ).alias("extra_minutes"),
    )


def main() -> None:
    spark = SparkSession.builder.appName("Extra rider wait").getOrCreate()
    spark.sparkContext.setLogLevel("WARN")
    source = DATA / "train_times"
    # The day stays text. If we give the columns, Spark does not read the files one more time.
    trips = spark.read.csv(
        str(source / "trips"),
        header=True,
        enforceSchema=False,
        schema="trip_uid string, trip_id string, route_id string, direction_id int, start_time long,"
        " vehicle_id string, last_observed long, marked_past long, num_updates int,"
        " num_schedule_changes int, num_schedule_rewrites int, day string",
    )
    stops = spark.read.csv(
        str(source / "stop_times"),
        header=True,
        enforceSchema=False,
        schema="trip_uid string, stop_id string, track string, arrival_time long,"
        " departure_time long, last_observed long, marked_past long, day string",
    )
    trains = keep_usual_stations(find_trains(trips, stops))
    result = add_extra(line_waits(station_waits(trains)).cache())

    target = str(DATA / "line_waits")
    result.coalesce(1).sortWithinPartitions(*LINE, "time").write.mode("overwrite").parquet(target)
    saved = spark.read.parquet(target)
    lines, rows = saved.select(F.count_distinct(*LINE), F.count("*")).first()
    print(f"Saved {rows:,} rows for {lines} lines and directions in {target}")
    spark.stop()


if __name__ == "__main__":
    main()
