import pandas as pd
import pytest

from subway_delays import routes
from subway_delays.example_trips import find_direction, find_place, pick_trip
from subway_delays.routes import Leg, Network

# The A goes from W1 to E1 in 20 minutes. The B goes the same way in 22 minutes.
# The C goes from W1 to M1. A short walk goes to M2, and the D goes from there to E1.
STOPS = pd.DataFrame(
    [
        ("A", "N", "W1", "M1", 10.0, 12),
        ("A", "N", "M1", "E1", 10.0, 12),
        ("B", "N", "W1", "E1", 22.0, 12),
        ("C", "N", "W1", "M1", 9.0, 12),
        ("D", "N", "M2", "E1", 9.0, 12),
        ("Z", "N", "W1", "E1", 1.0, 1),  # One train each hour: too few to help.
    ],
    columns=["line", "direction", "stop", "next_stop", "ride", "trains"],
)
WALKS = pd.DataFrame([("M1", "M2", 3.0)], columns=["start", "end", "minutes"])
STATIONS = pd.DataFrame(
    [(1, "West", "W1"), (2, "Middle", "M1; M2"), (3, "East", "E1")],
    columns=["complex_id", "stop_name", "gtfs_stop_ids"],
)


@pytest.fixture
def network(monkeypatch):
    monkeypatch.setattr(routes, "MAX_WAIT", 20)
    return Network(STOPS, WALKS, STATIONS)


def test_the_fastest_trip_includes_the_wait(network):
    trip = network.find_trip(1, 3)
    assert trip.minutes == 22.5  # 2.5 minutes of wait and 20 minutes of ride
    assert trip.legs == (Leg("A", "West", "East"),)


def test_other_routes_do_not_use_the_problem_line(network):
    advice = network.advise(1, 3, "A", ["A"])
    assert [(str(trip), extra) for trip, extra in advice.options] == [
        ("B from West to East", 2.0),
        ("C from West to Middle, then D from Middle to East", 3.5),
    ]
    assert advice.verdict == "Change to the other route"


def test_a_problem_on_the_other_route_changes_the_order(network):
    advice = network.advise(1, 3, "A", ["A"], late=["B"])
    assert [round(extra, 1) for _, extra in advice.options] == [3.5, 6.0]
    advice = network.advise(1, 3, "A", ["A"], late=["B", "C"])
    assert advice.verdict == "Change only if you expect a long delay"


def test_no_other_route(network):
    advice = network.advise(1, 3, "A", ["A", "B", "C"])
    assert (advice.verdict, advice.options) == ("No other subway route", [])
    assert network.advise(3, 1, "A", ["A"]) is None  # No train goes in this direction.


@pytest.mark.parametrize(
    ("extra", "no_service", "expected"),
    [
        (-2, False, "Change to the other route"),
        (4, False, "Change only if you expect a long delay"),
        (10, False, "Stay on this line"),
        (25, True, "Change to the other route"),
    ],
)
def test_verdict(extra, no_service, expected):
    assert routes.verdict([(None, extra)], no_service) == expected


class FakeTimetable:
    stop_names = {"W1": "West", "M1": "Middle", "E1": "East", "M2": "Middle"}
    directions = {("A", "East"): "N"}


def test_direction_of_the_alert():
    assert find_direction("Downtown A trains are delayed", "A", FakeTimetable()) == "S"
    assert find_direction("East-bound A trains are delayed", "A", FakeTimetable()) == "N"
    assert find_direction("A trains are delayed in both directions, uptown", "A", FakeTimetable()) is None


def test_the_trip_goes_through_the_place_of_the_problem(network):
    riders = pd.Series({(1, 2): 1000.0, (1, 3): 1.0, (2, 3): 1.0, (3, 1): 1000.0})
    for seed in range(20):
        origin, destination, line = pick_trip(
            "Northbound A trains are delayed at East.", ["A"], FakeTimetable(), network, riders, seed
        )
        assert destination == 3 and line == "A"
    for text in ("Southbound A trains are delayed at East.", "A trains are delayed."):
        assert pick_trip(text, ["A"], FakeTimetable(), network, riders, 0) is None


def test_place_names_with_a_different_sign():
    names = {"R14": "57 St-7 Av", "D15": "57 St"}
    assert find_place("Q trains are delayed at 57 St/7 Av.", set(names), names) == "R14"
