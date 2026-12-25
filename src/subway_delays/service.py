"""The prediction service: it predicts new live events, and gives the results to the web app.

Run:   uv run uvicorn subway_delays.service:app --port 8000
Look:  http://localhost:8000/docs
"""

import logging
import re
import threading
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import psycopg
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from subway_delays import live
from subway_delays.db import connect
from subway_delays.embeddings import Embedder
from subway_delays.gaps import find_gaps
from subway_delays.saved_model import SavedModel
from subway_delays.similar import SHOWN, PastEvent, alert_text, find_similar, usual_length

CHECK_SECONDS = 10  # How often we look for new alerts. The limit is one minute.
log = logging.getLogger("service")


def predict_forever(saved: SavedModel, stop: threading.Event) -> None:
    """Look for new events until the service stops. If the database is away, try again."""
    live_since = datetime.now(UTC)
    conn = None
    while not stop.is_set():
        try:
            if conn is None or conn.closed:
                conn = connect()
                conn.autocommit = True
                live.prepare(conn)
                log.info("Connected. Model %s.", saved.info["version"])
            live.predict_new(conn, saved, live_since)
        except psycopg.Error as error:
            log.error("Database problem, will try again: %s", error)
            if conn is not None:
                conn.close()
        except Exception:
            log.exception("Prediction failed, will try again")
        stop.wait(CHECK_SECONDS)
    if conn is not None:
        conn.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    app.state.saved = SavedModel.load()
    app.state.embed = Embedder()
    stop = threading.Event()
    worker = threading.Thread(target=predict_forever, args=(app.state.saved, stop), daemon=True)
    worker.start()
    yield
    stop.set()
    worker.join(timeout=5)


app = FastAPI(title="Subway delays", lifespan=lifespan)


class Alert(BaseModel):
    """A new alert, as the MTA writes it."""

    text: str = Field(min_length=10, max_length=2000)
    lines: list[str] = Field(min_length=1, max_length=30)
    status: str = "delays"


def similar_answer(events: list[PastEvent]) -> dict:
    if not events:
        return {"events": [], "counted": 0}
    middle, long_delays = usual_length(events)
    return {
        "counted": len(events),
        "middle_minutes": middle,
        "long_delays": long_delays,
        "events": [
            {
                "event_id": event.event_id,
                "started_at": event.started_at,
                "lines": event.lines,
                "text": event.text,
                "minutes": event.minutes,
                "link": event.link,
            }
            for event in events[:SHOWN]
        ],
    }


@app.get("/health")
def health(request: Request) -> dict:
    """Is the live data fresh, and how fast are the predictions?"""
    now = datetime.now(UTC)
    with connect() as conn:
        feed = live.last_poll(conn)
        numbers = live.live_numbers(conn)
        since = now - timedelta(days=1)
        polls = conn.execute(
            """
            SELECT polled_at FROM feed_polls
            WHERE feed = 'alerts' AND error IS NULL AND polled_at >= %s ORDER BY polled_at
            """,
            (since,),
        ).fetchall()
    times = [row[0] for row in polls]
    gaps = find_gaps(times, times[0], now) if times else []
    return {
        "is_fresh": feed.is_fresh(now),
        "last_poll": feed.polled_at,
        "gaps_last_day": len(gaps),
        "model_version": request.app.state.saved.info["version"],
        **numbers,
    }


@app.get("/live")
def live_events() -> dict:
    """The current problems, with the chance of a long delay."""
    now = datetime.now(UTC)
    with connect() as conn:
        feed = live.last_poll(conn)
        events = live.current_events(conn, now)
    return {"is_fresh": feed.is_fresh(now), "last_poll": feed.polled_at, "events": events}


@app.get("/live/{event_id}/similar")
def similar_events(event_id: int, request: Request) -> dict:
    """Past events like this one, and how long they lasted."""
    with connect() as conn:
        row = conn.execute(
            """
            SELECT p.text, p.alert_seen_at, (
                SELECT array_agg(DISTINCT route)
                FROM alert_versions AS a, unnest(a.routes) AS route
                WHERE a.alert_id LIKE 'lmm:alert:' || p.event_id || ':%%'
            )
            FROM live_predictions AS p WHERE p.event_id = %s
            """,
            (event_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "There is no live event with this number.")
        text, now, lines = row
        return similar_answer(find_similar(conn, request.app.state.embed, text, lines or [], now))


@app.post("/predict")
def predict(alert: Alert, request: Request) -> dict:
    """Predict one alert that a person typed."""
    now = datetime.now(UTC)
    text = re.sub(r"\[(\w+)\]", r"\1", alert.text.replace("][", "] ["))  # "[N][Q]" becomes "N Q"
    text = alert_text(text, "")
    lines = sorted(set(alert.lines))
    with connect() as conn:
        event = {
            "started_at": now,
            "routes": lines,
            "statuses": [alert.status],
            "header": text,
            "description": "",
            "recent_events": live.count_recent(conn, now),
        }
        chances, rules, inputs = request.app.state.saved.predict(live.model_inputs([event]))
        similar = find_similar(conn, request.app.state.embed, text, lines, now)
    return {
        "chance": float(chances[0]),
        "rule_chance": float(rules[0]),
        "cause": inputs["cause"].iloc[0],
        "similar": similar_answer(similar),
    }


@app.get("/model")
def model(request: Request) -> dict:
    """Facts and test scores of the model that runs now."""
    return request.app.state.saved.info
