"""Find other subway routes when a line has a problem. docs/route-advice.md explains this."""

import heapq
import zipfile
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from subway_delays.route_data import FOLDER, STATIONS, TIMETABLE

# The usual extra wait that we measured in step 5 (docs/extra-wait.md), in minutes.
# These are typical numbers for all events. They are not a prediction for one event.
SHORT_DELAY = 4  # between 2.6 (10 minutes or less) and 6.3 (10 to 30 minutes)
LONG_DELAY = 10  # more than 30 minutes
MAX_OPTIONS = 3
MAX_WAIT = 30  # minutes. A line with fewer trains does not help.
SAME_LINE = {"6X": "6", "7X": "7", "FX": "F"}  # express trains with the same name for riders
NAMES = {"GS": "42 St Shuttle", "FS": "Franklin Av Shuttle", "H": "Rockaway Park Shuttle"}
DAYS = ["Weekday"] * 5 + ["Saturday", "Sunday"]


def rider_line(line: str) -> str:
    return SAME_LINE.get(line, line)


@dataclass(frozen=True)
class Leg:
    line: str
    start: str
    end: str


@dataclass(frozen=True)
class Trip:
    minutes: float
    legs: tuple[Leg, ...]

    @property
    def lines(self) -> set[str]:
        return {leg.line for leg in self.legs}

    def __str__(self) -> str:
        return ", then ".join(
            f"{NAMES.get(leg.line, leg.line)} from {leg.start} to {leg.end}" for leg in self.legs
        )


@dataclass(frozen=True)
class Advice:
    verdict: str
    stay: Trip
    options: list[tuple[Trip, float]] = field(default_factory=list)  # a trip, and its extra minutes


class Network:
    """The subway at one hour of the day, as a graph.

    A node is a platform ("place", stop) or a train at a stop ("train", line, direction, stop).
    An edge costs minutes: a ride, a walk, or the usual wait for the next train.
    """

    def __init__(self, stops: pd.DataFrame, walks: pd.DataFrame, stations: pd.DataFrame) -> None:
        """stops: one row for each departure, with line, direction, stop, next_stop, ride, trains."""
        self.edges = defaultdict(list)  # node: [(next node, minutes)]
        waits = stops.groupby(["line", "direction", "stop"])["trains"].sum()
        for (line, direction, stop), trains in waits.items():
            # A rider who comes at any time waits half of the time between two trains.
            wait = 60 / trains / 2
            if wait <= MAX_WAIT:
                self.edges["place", stop].append((("train", line, direction, stop), wait))
        for row in stops.itertuples(index=False):
            here = ("train", row.line, row.direction, row.stop)
            there = ("train", row.line, row.direction, row.next_stop)
            self.edges[here].append((there, row.ride))
            self.edges[there].append((("place", row.next_stop), 0.0))
        for row in walks.itertuples(index=False):
            self.edges["place", row.start].append((("place", row.end), row.minutes))

        self.station_names = dict(zip(stations["complex_id"], stations["stop_name"], strict=True))
        self.platforms = {
            row.complex_id: [stop.strip() for stop in row.gtfs_stop_ids.split(";")]
            for row in stations.itertuples(index=False)
        }
        self.station_of = {
            stop: station for station, stops in self.platforms.items() for stop in stops
        }

    def find_trip(
        self,
        origin: int,
        destination: int,
        only: str | None = None,
        without: Iterable[str] = (),
        late: Iterable[str] = (),
    ) -> Trip | None:
        """The fastest trip (Dijkstra). A line in "late" costs a short delay more."""
        without, late = set(without), set(late)
        goals = {("place", stop) for stop in self.platforms[destination]}
        queue = [(0.0, number, ("place", stop), None) for number, stop in enumerate(self.platforms[origin])]
        heapq.heapify(queue)
        number = len(queue)  # The queue needs a number to compare two nodes with the same time.
        came_from = {}
        while queue:
            minutes, _, node, previous = heapq.heappop(queue)
            if node in came_from:
                continue
            came_from[node] = previous
            if node in goals:
                return Trip(minutes, self._legs(node, came_from))
            for following, cost in self.edges.get(node, ()):
                if following in came_from:
                    continue
                if node[0] == "place" and following[0] == "train":
                    line = following[1]
                    if line in without or (only and line != only):
                        continue
                    if line in late:
                        cost += SHORT_DELAY
                if only and node[0] == "place" and following[0] == "place":
                    continue  # A direct trip has no walk between platforms.
                number += 1
                heapq.heappush(queue, (minutes + cost, number, following, node))
        return None

    def _legs(self, node: tuple, came_from: dict) -> tuple[Leg, ...]:
        path = [node]
        while (node := came_from[node]) is not None:
            path.append(node)
        path.reverse()
        legs = []
        for before, here, after in zip(path, path[1:], path[2:], strict=False):
            if before[0] == "place" and here[0] == "train":
                start = here
            if here[0] == "train" and after[0] == "place":
                legs.append(Leg(start[1], self.stop_name(start[3]), self.stop_name(here[3])))
        return tuple(legs)

    def stop_name(self, stop: str) -> str:
        return self.station_names[self.station_of[stop]]

    def advise(
        self,
        origin: int,
        destination: int,
        line: str,
        problem_lines: Iterable[str],
        late: Iterable[str] = (),
        no_service: bool = False,
    ) -> Advice | None:
        """Compare the usual direct trip on "line" with trips that avoid all problem lines."""
        stay = self.find_trip(origin, destination, only=line)
        if stay is None:
            return None
        without = set(problem_lines) | {line}
        options = []
        while len(options) < MAX_OPTIONS:
            trip = self.find_trip(origin, destination, without=without, late=late)
            if trip is None:
                break
            if not trip.legs:  # The two stations are so near that riders can walk.
                break
            options.append((trip, trip.minutes - stay.minutes))
            # The next option must not use the first line of this one.
            without = without | {trip.legs[0].line}
        return Advice(verdict(options, no_service), stay, options)


def verdict(options: list[tuple[Trip, float]], no_service: bool = False) -> str:
    """Change only if the other route costs less time than the delay usually does."""
    if not options:
        return "No other subway route"
    extra = options[0][1]
    if no_service or extra < SHORT_DELAY:
        return "Change to the other route"
    if extra < LONG_DELAY:
        return "Change only if you expect a long delay"
    return "Stay on this line"


class Timetable:
    """The normal MTA timetable. It gives a network for each day type and hour."""

    def __init__(self, folder: Path = FOLDER) -> None:
        if not (folder / TIMETABLE).exists():
            raise SystemExit("First run: uv run python -m subway_delays.route_data")
        with zipfile.ZipFile(folder / TIMETABLE) as archive:
            trips, times, walks, stops = (
                pd.read_csv(archive.open(f"{name}.txt"), dtype=str)
                for name in ("trips", "stop_times", "transfers", "stops")
            )
        self.stop_names = dict(zip(stops["stop_id"], stops["stop_name"], strict=True))
        times = times.merge(trips, on="trip_id")
        times["stop_sequence"] = times["stop_sequence"].astype(int)
        times = times.sort_values(["trip_id", "stop_sequence"])
        times["line"] = times["route_id"].map(rider_line)
        times["direction"] = times["direction_id"].map({"0": "N", "1": "S"})
        times["stop"] = times["stop_id"].str[:-1]  # The last letter is the direction.
        leaves, arrives = minutes(times["departure_time"]), minutes(times["arrival_time"])
        same_trip = times["trip_id"].eq(times["trip_id"].shift(-1))
        times["next_stop"] = times["stop"].shift(-1)
        times["ride"] = arrives.shift(-1) - leaves
        times["hour"] = (leaves // 60 % 24).astype(int)
        self.departures = times.loc[
            same_trip, ["service_id", "hour", "line", "direction", "stop", "next_stop", "ride"]
        ]
        self.directions = {
            (line, sign): direction
            for line, sign, direction in times[["line", "trip_headsign", "direction"]]
            .drop_duplicates()
            .itertuples(index=False)
        }
        walks = walks[walks["from_stop_id"] != walks["to_stop_id"]]
        self.walks = pd.DataFrame(
            {
                "start": walks["from_stop_id"],
                "end": walks["to_stop_id"],
                "minutes": walks["min_transfer_time"].astype(float) / 60,
            }
        )
        self.stations = pd.read_csv(folder / STATIONS, dtype={"gtfs_stop_ids": str})
        self.networks = {}

    def network(self, weekday: int, hour: int) -> Network:
        """Monday is 0."""
        key = DAYS[weekday], hour
        if key not in self.networks:
            rows = self.departures
            rows = rows[(rows["service_id"] == key[0]) & (rows["hour"] == hour)]
            groups = rows.groupby(["line", "direction", "stop", "next_stop"])["ride"]
            stops = groups.agg(ride="median", trains="size").reset_index()
            self.networks[key] = Network(stops, self.walks, self.stations)
        return self.networks[key]


def minutes(clock: pd.Series) -> pd.Series:
    """Change "25:10:30" to minutes. The MTA uses hours after 24 for trains after midnight."""
    parts = clock.str.split(":", expand=True).astype(int)
    return parts[0] * 60 + parts[1] + parts[2] / 60
