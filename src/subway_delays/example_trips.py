"""Choose a real trip that an alert affects. The check of step 7 uses it."""

import random
import re
from collections import defaultdict

import pandas as pd

from subway_delays.routes import Network, Timetable, rider_line

DIRECTION_WORDS = {"N": r"\b(?:northbound|uptown)\b", "S": r"\b(?:southbound|downtown)\b"}


def find_direction(text: str, line: str, timetable: Timetable) -> str | None:
    """Return "N" or "S", or None if the alert does not say it clearly."""
    if re.search("both directions", text, re.I):
        return None
    found = {sign for sign, words in DIRECTION_WORDS.items() if re.search(words, text, re.I)}
    for (sign_line, last_stop), direction in timetable.directions.items():
        if sign_line == line and f"{last_stop}-bound" in text:
            found.add(direction)
    return found.pop() if len(found) == 1 else None


def find_place(text: str, stops: set[str], stop_names: dict[str, str]) -> str | None:
    """Find the station of the problem, for example "at 34 St-Herald Sq"."""
    text = text.replace("/", "-")  # The alerts and the timetable do not use the same sign.
    places = []
    for stop in stops:
        name = stop_names[stop].replace("/", "-")
        if match := re.search(rf"\b(?:at|near) {re.escape(name)}(?![\w-])", text):
            places.append((match.start(), stop))
    return min(places)[1] if places else None


def ride_stops(network: Network, line: str, direction: str) -> tuple[dict, dict]:
    """For each stop: the stops after it, and the stops before it, on the same line."""
    following, before = defaultdict(set), defaultdict(set)
    for node, edges in list(network.edges.items()):
        if node[:3] == ("train", line, direction):
            for there, _ in edges:
                if there[0] == "train":
                    following[node[3]].add(there[3])
                    before[there[3]].add(node[3])
    return following, before


def reach(start: str, steps: dict[str, set[str]]) -> set[str]:
    seen, waiting = {start}, [start]
    while waiting:
        for stop in steps.get(waiting.pop(), ()):
            if stop not in seen:
                seen.add(stop)
                waiting.append(stop)
    return seen


def pick_trip(
    text: str, lines: list[str], timetable: Timetable, network: Network, riders: pd.Series, seed: int
) -> tuple[int, int, str] | None:
    """Return origin, destination and line, or None if the alert names no station on its lines.

    The trip goes through the station of the problem. Trips with more riders are more likely.
    """
    for line in dict.fromkeys(map(rider_line, lines)):
        wanted = find_direction(text, line, timetable)
        pairs = set()
        for direction in "NS" if wanted is None else wanted:
            following, before = ride_stops(network, line, direction)
            stops = set(following) | set(before)
            place = find_place(text, stops, timetable.stop_names)
            if place is None:
                continue
            for origin in reach(place, before):
                for destination in reach(place, following):
                    pairs.add((network.station_of.get(origin), network.station_of.get(destination)))
        possible = riders[riders.index.isin(pairs)]
        possible = possible[possible > 0]
        if len(possible):
            origin, destination = random.Random(seed).choices(list(possible.index), list(possible))[0]
            return origin, destination, line
    return None
