"""Download the live MTA feeds and turn them into rows."""

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime

import requests
from google.transit import gtfs_realtime_pb2

BASE_URL = "https://api-endpoint.mta.info/Dataservice/mtagtfsfeeds/"
ALERTS = "alerts"
FEEDS = {
    ALERTS: "camsys%2Fsubway-alerts.json",
    "trains-1234567": "nyct%2Fgtfs",
    "trains-ace": "nyct%2Fgtfs-ace",
    "trains-bdfm": "nyct%2Fgtfs-bdfm",
    "trains-g": "nyct%2Fgtfs-g",
    "trains-jz": "nyct%2Fgtfs-jz",
    "trains-nqrw": "nyct%2Fgtfs-nqrw",
    "trains-l": "nyct%2Fgtfs-l",
    "trains-si": "nyct%2Fgtfs-si",
}
MERCURY = "transit_realtime.mercury_alert"


@dataclass
class Snapshot:
    """The result of one request to one feed."""

    feed: str
    polled_at: datetime
    feed_time: datetime | None = None
    rows: list[dict] = field(default_factory=list)
    error: str | None = None


def fetch(feed: str) -> Snapshot:
    """Read one feed. A failure becomes a snapshot with an error, so other feeds continue."""
    polled_at = datetime.now(UTC)
    try:
        response = requests.get(BASE_URL + FEEDS[feed], timeout=20)
        response.raise_for_status()
        parse = parse_alerts if feed == ALERTS else parse_trains
        feed_time, rows = parse(response.content)
        return Snapshot(feed, polled_at, feed_time, rows)
    except Exception as error:
        return Snapshot(feed, polled_at, error=f"{type(error).__name__}: {error}"[:500])


def parse_alerts(content: bytes) -> tuple[datetime, list[dict]]:
    message = json.loads(content)
    rows = []
    for entity in message["entity"]:
        alert = entity["alert"]
        mercury = alert.get(MERCURY, {})
        raw = json.dumps(entity, sort_keys=True)
        id_parts = entity["id"].split(":")
        rows.append(
            {
                "alert_id": entity["id"],
                "content_hash": hashlib.sha256(raw.encode()).hexdigest(),
                "event_id": id_parts[2] if len(id_parts) > 2 else None,
                "alert_type": mercury.get("alert_type"),
                "routes": sorted(
                    {e["route_id"] for e in alert.get("informed_entity", []) if "route_id" in e}
                ),
                "header": _english(alert.get("header_text")),
                "description": _english(alert.get("description_text")),
                "created_at": _time(mercury.get("created_at")),
                "updated_at": _time(mercury.get("updated_at")),
                "raw": raw,
            }
        )
    return _time(message["header"]["timestamp"]), rows


def parse_trains(content: bytes) -> tuple[datetime, list[dict]]:
    message = gtfs_realtime_pb2.FeedMessage()
    message.ParseFromString(content)
    if not message.header.timestamp:
        raise ValueError("The train feed has no time")
    rows = []
    for entity in message.entity:
        if not entity.HasField("vehicle"):
            continue
        vehicle = entity.vehicle
        if not (vehicle.trip.trip_id and vehicle.trip.start_date and vehicle.stop_id):
            continue
        stopped = vehicle.current_status == gtfs_realtime_pb2.VehiclePosition.STOPPED_AT
        rows.append(
            {
                "start_date": datetime.strptime(vehicle.trip.start_date, "%Y%m%d").date(),
                "trip_id": vehicle.trip.trip_id,
                "stop_id": vehicle.stop_id,
                "route_id": vehicle.trip.route_id,
                "arrived_at": _time(vehicle.timestamp) if stopped else None,
            }
        )
    return _time(message.header.timestamp), rows


def _english(text: dict | None) -> str:
    translations = (text or {}).get("translation", [])
    return next((t["text"] for t in translations if t.get("language") == "en"), "")


def _time(seconds: int | None) -> datetime | None:
    return datetime.fromtimestamp(int(seconds), UTC) if seconds else None
