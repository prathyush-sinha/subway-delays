"""Find similar past events by the meaning of the alert text. docs/similar-events.md explains this.

Build:   uv run python -m subway_delays.similar build
Search:  uv run python -m subway_delays.similar "Uptown A trains are delayed due to a signal problem" A
"""

import re
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.resources import files
from statistics import median

import numpy as np
import psycopg

from subway_delays.db import connect
from subway_delays.embeddings import Embedder

LONG_DELAY = 30  # minutes
SHOWN = 5  # events that a person sees
COUNTED = 20  # events for the usual length
LINE_BONUS = 0.05  # We chose this on the 2025 events.
SAVE_EVERY = 5_000  # events

MISSING = """
SELECT event_id, header, description
FROM alert_events LEFT JOIN event_vectors USING (event_id)
WHERE is_usable AND event_vectors.event_id IS NULL
ORDER BY event_id
"""


@dataclass(frozen=True)
class PastEvent:
    event_id: int
    started_at: datetime
    lines: list[str]
    text: str
    minutes: float
    similarity: float

    @property
    def link(self) -> str:
        """All alerts of this event, on the New York State data site."""
        return f"https://data.ny.gov/resource/7kct-peq7.json?event_id={self.event_id}&$order=update_number"


def sql(name: str) -> str:
    return files("subway_delays").joinpath(name).read_text(encoding="utf-8")


def alert_text(header: str, description: str) -> str:
    """The same text that the models of step 6 use."""
    description = re.sub("Planned Work Reminder.*", "", description, flags=re.S)
    return " ".join(f"{header} {description}".split())


def to_sql(vector: np.ndarray) -> str:
    return "[" + ",".join(f"{number:.6g}" for number in vector) + "]"


def build(conn: psycopg.Connection, embed: Embedder) -> int:
    """Add the events that have no vector yet. You can stop it and run it again."""
    conn.execute(sql("similar_table.sql"))
    conn.commit()
    rows = conn.execute(MISSING).fetchall()
    for start in range(0, len(rows), SAVE_EVERY):
        part = rows[start : start + SAVE_EVERY]
        texts = [alert_text(header, description) for _, header, description in part]
        vectors = embed(texts)
        with conn.cursor().copy("COPY event_vectors (event_id, text, embedding) FROM STDIN") as copy:
            for (event_id, _, _), text, vector in zip(part, texts, vectors, strict=True):
                copy.write_row((event_id, text, to_sql(vector)))
        conn.commit()
        print(f"{start + len(part):,} of {len(rows):,} events", flush=True)
    return len(rows)


def find_similar(
    conn: psycopg.Connection,
    embed: Embedder,
    text: str,
    lines: list[str],
    now: datetime | None = None,
    count: int = COUNTED,
) -> list[PastEvent]:
    """Return past events, the most similar first. "now" is the time of the new alert."""
    values = {
        "vector": to_sql(embed([text])[0]),
        "lines": lines,
        "line_bonus": LINE_BONUS,
        "now": now or datetime.now(UTC),
        "count": count,
    }
    return [PastEvent(*row) for row in conn.execute(sql("similar_search.sql"), values)]


def usual_length(events: list[PastEvent]) -> tuple[float, int]:
    """The middle length in minutes, and how many events were long delays."""
    minutes = [event.minutes for event in events]
    return median(minutes), sum(value > LONG_DELAY for value in minutes)


def main() -> None:
    match sys.argv[1:]:
        case ["build"]:
            with connect() as conn:
                print(f"Added {build(conn, Embedder()):,} events.")
        case [text, *lines]:
            with connect() as conn:
                events = find_similar(conn, Embedder(), text, lines)
            middle, long_delays = usual_length(events)
            print(f"{len(events)} similar events: the middle one took {middle:.0f} min.")
            print(f"{long_delays} took more than 30 min.\n")
            for event in events[:SHOWN]:
                print(f"{event.started_at:%Y-%m-%d}  {event.minutes:4.0f} min  {event.text[:200]}")
        case _:
            raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
