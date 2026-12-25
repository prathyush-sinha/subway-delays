import json
from datetime import UTC, datetime, timedelta

from google.transit import gtfs_realtime_pb2

from subway_delays.feeds import ALERTS, Snapshot, parse_alerts, parse_trains
from subway_delays.gaps import find_gaps, good_polls
from subway_delays.store import save

NOON = datetime(2026, 12, 24, 12, tzinfo=UTC)
MINUTE = timedelta(minutes=1)


def alert_feed(text: str) -> bytes:
    alert = {
        "informed_entity": [{"route_id": "Q"}, {"route_id": "N"}, {"agency_id": "MTASBWY"}],
        "header_text": {
            "translation": [
                {"text": f"<p>{text}</p>", "language": "en-html"},
                {"text": text, "language": "en"},
            ]
        },
        "transit_realtime.mercury_alert": {"created_at": 1798142785, "alert_type": "Delays"},
    }
    return json.dumps(
        {"header": {"timestamp": 1798147258}, "entity": [{"id": "lmm:alert:281802:26", "alert": alert}]}
    ).encode()


def train_feed(stop_id: str, stopped: bool, time: datetime) -> bytes:
    message = gtfs_realtime_pb2.FeedMessage()
    message.header.gtfs_realtime_version = "2.0"
    message.header.timestamp = int(time.timestamp())
    vehicle = message.entity.add(id="1").vehicle
    vehicle.trip.trip_id = "089650_2..N"
    vehicle.trip.start_date = "20261224"
    vehicle.trip.route_id = "2"
    vehicle.stop_id = stop_id
    vehicle.timestamp = int(time.timestamp())
    vehicle.current_status = 1 if stopped else 2
    return message.SerializeToString()


def test_alert_versions_are_saved_once_each(conn):
    texts = ["Trains are delayed", "Trains are delayed", "Trains run again"]
    for i, text in enumerate(texts):
        feed_time, rows = parse_alerts(alert_feed(text))
        save(conn, Snapshot(ALERTS, NOON + i * MINUTE, feed_time, rows))

    saved = conn.execute(
        "SELECT event_id, routes, header, first_seen, last_seen FROM alert_versions ORDER BY first_seen"
    ).fetchall()
    assert saved == [
        ("281802", ["N", "Q"], "Trains are delayed", NOON, NOON + MINUTE),
        ("281802", ["N", "Q"], "Trains run again", NOON + 2 * MINUTE, NOON + 2 * MINUTE),
    ]


def test_train_stop_keeps_first_arrival(conn):
    steps = [("205N", False), ("205N", True), ("205N", True), ("204N", False)]
    for i, (stop_id, stopped) in enumerate(steps):
        feed_time, rows = parse_trains(train_feed(stop_id, stopped, NOON + i * MINUTE))
        save(conn, Snapshot("trains-1234567", feed_time, feed_time, rows))

    saved = conn.execute(
        "SELECT stop_id, first_seen, last_seen, arrived_at FROM train_stops ORDER BY first_seen"
    ).fetchall()
    assert saved == [
        ("205N", NOON, NOON + 2 * MINUTE, NOON + MINUTE),
        ("204N", NOON + 3 * MINUTE, NOON + 3 * MINUTE, None),
    ]


def test_failed_request_is_logged(conn):
    save(conn, Snapshot(ALERTS, NOON, error="Timeout"))
    assert conn.execute("SELECT feed_time, error FROM feed_polls").fetchall() == [(None, "Timeout")]


def test_find_gaps_includes_the_time_since_the_last_request():
    times = [NOON + 5 * MINUTE, NOON + 50 * MINUTE]
    assert find_gaps(times, NOON, NOON + 100 * MINUTE) == [
        (NOON + 5 * MINUTE, NOON + 50 * MINUTE),
        (NOON + 50 * MINUTE, NOON + 100 * MINUTE),
    ]


def test_only_the_alert_feed_can_stay_the_same(conn):
    """The MTA does not change the alert feed when there is no news. That is not a gap."""
    old = NOON - 60 * MINUTE
    save(conn, Snapshot(ALERTS, NOON, old))
    save(conn, Snapshot(ALERTS, NOON + MINUTE, error="Timeout"))
    save(conn, Snapshot("trains-g", NOON, old))
    save(conn, Snapshot("trains-l", NOON, NOON))

    good = good_polls(conn, NOON, NOON + 5 * MINUTE)
    assert (good[ALERTS], good["trains-g"], good["trains-l"]) == ([NOON], [], [NOON])
