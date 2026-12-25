"""Score 50 examples by hand. This is the check for step 7. docs/similar-events.md explains it.

Prepare:  uv run python -m subway_delays.examples_check prepare
Read:     uv run python -m subway_delays.examples_check
Score:    uv run python -m subway_delays.examples_check score
"""

import csv
import json
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg
from sklearn.feature_extraction.text import TfidfVectorizer

from subway_delays.db import PROJECT_ROOT, connect
from subway_delays.embeddings import Embedder
from subway_delays.end_check import likely_range
from subway_delays.example_trips import pick_trip
from subway_delays.route_data import FOLDER, TRIPS
from subway_delays.routes import NAMES, Timetable, rider_line
from subway_delays.similar import (
    COUNTED,
    SHOWN,
    PastEvent,
    alert_text,
    find_similar,
    usual_length,
)
from subway_delays.summary import summarize

NEW_YORK = "America/New_York"
EXAMPLES_PATH = PROJECT_ROOT / "checks" / "examples.json"
ANSWERS_PATH = PROJECT_ROOT / "checks" / "examples.csv"
FIRST_DAY = "2026-09-01 00:00 America/New_York"  # The timetable fits these months.
SAMPLE_SIZE = 50
NEEDED = 0.8  # the share of good answers for each part
PAUSE = 5  # seconds between two Gemini requests: the free tier has a limit for each minute
PORT = 8766
COLUMNS = ["event_id", "search", "summary", "route", "note"]
CHOICES = {
    "search": {"a", "b", "both", "neither"},
    "summary": {"yes", "no"},
    "route": {"yes", "no"},
}

CANDIDATES = """
SELECT event_id, started_at, routes, statuses, header, description
FROM alert_events
WHERE is_usable AND started_at >= %s::timestamptz
ORDER BY md5(event_id || ' step 7')
"""

# Other problems at the time of the alert. Without a "fixed" alert, we count a problem for two hours.
OTHER_PROBLEMS = """
SELECT DISTINCT unnest(routes)
FROM alert_events
WHERE is_unplanned AND first_state = 'active' AND event_id <> %(event_id)s
    AND started_at BETWEEN %(now)s - interval '1 day' AND %(now)s
    AND coalesce(fixed_at, started_at + interval '2 hours') > %(now)s
"""


class KeywordSearch:
    """The method that we compare with. It counts equal words, and rare words count more."""

    def __init__(self, conn: psycopg.Connection) -> None:
        self.rows = conn.execute(
            """
            SELECT event_id, started_at, routes, text, minutes_to_fix, fixed_at
            FROM event_vectors JOIN alert_events USING (event_id)
            WHERE is_usable ORDER BY event_id
            """
        ).fetchall()
        self.fixed_at = pd.to_datetime([row[5] for row in self.rows], utc=True)
        # This pattern keeps names with one letter or digit, for example the A and the 4.
        self.words = TfidfVectorizer(sublinear_tf=True, token_pattern=r"(?u)\b\w+\b")
        self.table = self.words.fit_transform(row[3] for row in self.rows)

    def find(self, text: str, now: datetime, count: int = SHOWN) -> list[PastEvent]:
        scores = (self.table @ self.words.transform([text]).T).toarray().ravel()
        scores[self.fixed_at >= now] = -1
        best = np.argsort(-scores, kind="stable")[:count]
        return [PastEvent(*self.rows[i][:5], float(scores[i])) for i in best]


def show_event(event: PastEvent) -> dict:
    return {
        "id": event.event_id,
        "date": f"{pd.Timestamp(event.started_at).tz_convert(NEW_YORK):%Y-%m-%d}",
        "minutes": round(event.minutes),
        "text": event.text,
        "link": event.link,
    }


def show_trip(trip, extra: float = 0) -> dict:
    return {"text": str(trip), "minutes": round(trip.minutes), "extra": round(extra)}


def make_examples(
    conn: psycopg.Connection, embed: Embedder, timetable: Timetable, riders: pd.Series, size: int
) -> list[dict]:
    """Search and give route advice for random events. This part does not use Gemini."""
    keywords = KeywordSearch(conn)
    examples, skipped = [], 0
    for event_id, started_at, routes, statuses, header, description in conn.execute(
        CANDIDATES, (FIRST_DAY,)
    ).fetchall():
        if len(examples) == size:
            break
        text = alert_text(header, description)
        local = pd.Timestamp(started_at).tz_convert(NEW_YORK)
        network = timetable.network(local.weekday(), local.hour)
        trip = pick_trip(text, routes, timetable, network, riders, seed=event_id)
        if trip is None:
            skipped += 1
            continue
        origin, destination, line = trip
        values = {"event_id": event_id, "now": started_at}
        late = {rider_line(name) for (name,) in conn.execute(OTHER_PROBLEMS, values)}
        advice = network.advise(
            origin,
            destination,
            line,
            problem_lines=map(rider_line, routes),
            late=late,
            no_service=any("suspended" in status for status in statuses),
        )
        if advice is None:
            skipped += 1
            continue
        similar = find_similar(conn, embed, text, routes, now=started_at, count=COUNTED)
        middle, long_delays = usual_length(similar)
        examples.append(
            {
                "id": event_id,
                "time": f"{local:%a %b %d, %Y, %H:%M}",
                "text": text,
                "lines": routes,
                "meaning": [show_event(event) for event in similar[:SHOWN]],
                "keyword": [show_event(event) for event in keywords.find(text, started_at)],
                "usual": f"Of the {len(similar)} most similar events, the middle one took "
                f"{middle:.0f} minutes. {long_delays} took more than 30 minutes.",
                "origin": network.station_names[origin],
                "destination": network.station_names[destination],
                "line": NAMES.get(line, line),
                "verdict": advice.verdict,
                "stay": show_trip(advice.stay),
                "options": [show_trip(option, extra) for option, extra in advice.options],
                "late": sorted(late - {rider_line(name) for name in routes}),
                "summary": "",
                "source": "",
            }
        )
    print(f"Made {len(examples)} examples. We skipped {skipped} events: the alert "
          "names no station on its lines, or no usual trip goes through it.")  # fmt: skip
    return examples


def add_summaries(examples: list[dict], path: Path, write=summarize, pause: float = PAUSE) -> None:
    """Ask Gemini for the missing summaries. Each one is saved at once, so you can run this again."""
    missing = [example for example in examples if example["source"] != "gemini"]
    for number, example in enumerate(missing, start=1):
        events = [
            PastEvent(item["id"], datetime.fromisoformat(item["date"]), [], item["text"], item["minutes"], 0)
            for item in example["meaning"]
        ]
        example["summary"], example["source"] = write(example["text"], events)
        save_json(path, examples)
        print(f"Summary {number} of {len(missing)}: {example['source']}", flush=True)
        if "GEMINI_API_KEY" in example["source"]:
            raise SystemExit("Put your key in .env, then run this command again.")
        if number < len(missing):
            time.sleep(pause)


def save_json(path: Path, examples: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".partial")
    partial.write_text(json.dumps(examples, indent=1, ensure_ascii=False), encoding="utf-8")
    partial.replace(path)


def read_examples(path: Path) -> list[dict]:
    if not path.exists():
        raise SystemExit("First run: uv run python -m subway_delays.examples_check prepare")
    return json.loads(path.read_text(encoding="utf-8"))


def prepare(path: Path = EXAMPLES_PATH) -> None:
    if path.exists():
        examples = read_examples(path)
    else:
        riders = pd.read_csv(FOLDER / TRIPS).groupby(["origin", "destination"])["riders"].sum()
        with connect() as conn:
            examples = make_examples(conn, Embedder(), Timetable(), riders, SAMPLE_SIZE)
        save_json(path, examples)
    add_summaries(examples, path)
    left = sum(example["source"] != "gemini" for example in examples)
    print(f"{len(examples) - left} of {len(examples)} examples have a Gemini summary.")
    if left:
        print("Run this command again later. It asks only for the missing summaries.")


def order(example: dict) -> tuple[str, str]:
    """Which method is list A, and which is list B. The page does not tell you."""
    return ("meaning", "keyword") if hash_bit(example["id"]) else ("keyword", "meaning")


def hash_bit(event_id: int) -> bool:
    return bool(np.random.default_rng(event_id).integers(2))


def same_lists(example: dict) -> bool:
    return [e["id"] for e in example["meaning"]] == [e["id"] for e in example["keyword"]]


def read_answers(path: Path) -> dict[int, dict[str, str]]:
    if not path.exists():
        return {}
    # utf-8-sig also accepts a file that Excel saved.
    with path.open(encoding="utf-8-sig", newline="") as file:
        return {int(row.pop("event_id")): row for row in csv.DictReader(file)}


def write_answers(path: Path, answers: dict[int, dict[str, str]]) -> None:
    partial = path.with_suffix(".partial")
    with partial.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows({"event_id": event_id, **row} for event_id, row in answers.items())
    partial.replace(path)


def for_page(example: dict, answer: dict[str, str] | None) -> dict:
    first, second = order(example)
    hidden = {"meaning", "keyword", "source"}
    return {
        **{name: value for name, value in example.items() if name not in hidden},
        "a": example[first],
        "b": example[second],
        "cited": example["meaning"],
        "same": same_lists(example),
        "answer": answer or {},
    }


def make_handler(examples: list[dict], path: Path) -> type[BaseHTTPRequestHandler]:
    page = files("subway_delays").joinpath("examples_check.html").read_bytes()
    by_id = {example["id"]: example for example in examples}
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/":
                self.reply(200, page, "text/html; charset=utf-8")
            elif self.path == "/examples":
                answers = read_answers(path)
                data = [for_page(example, answers.get(example["id"])) for example in examples]
                self.reply(200, json.dumps(data).encode())
            else:
                self.reply(404, b"{}")

        def do_POST(self) -> None:
            # Other web pages cannot send this content type without permission.
            if self.path != "/answer" or self.headers.get("Content-Type") != "application/json":
                self.reply(400, b"{}")
                return
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if data["id"] not in by_id or any(data[key] not in CHOICES[key] for key in CHOICES):
                self.reply(400, b"{}")
                return
            row = {key: data[key] for key in CHOICES} | {"note": data["note"].strip()}
            try:
                with lock:
                    answers = read_answers(path)
                    answers[data["id"]] = row
                    write_answers(path, answers)
            except OSError as error:  # For example, the file is open in Excel.
                print(f"Not saved: {error}")
                self.reply(500, b"{}")
                return
            self.reply(200, b"{}")

        def reply(self, status: int, body: bytes, kind: str = "application/json") -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args) -> None:
            pass

    return Handler


def read() -> None:
    """Open the page. Each answer is saved at once."""
    examples = read_examples(EXAMPLES_PATH)
    if left := sum(example["source"] != "gemini" for example in examples):
        raise SystemExit(f"{left} examples have no Gemini summary. Run the prepare command again.")
    with ThreadingHTTPServer(("127.0.0.1", PORT), make_handler(examples, ANSWERS_PATH)) as server:
        url = f"http://127.0.0.1:{PORT}"
        print(f"The page is open at {url}\nAnswers: {ANSWERS_PATH}")
        print("Press Ctrl+C to stop. You can continue later.")
        webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("Stopped. Your answers are saved.")


def count_good(examples: list[dict], answers: dict[int, dict[str, str]]) -> dict[str, int]:
    """Translate list A and list B to the two methods, and count the answers."""
    counts = dict.fromkeys(("meaning", "keyword", "both", "neither"), 0)
    for example in examples:
        chosen = answers[example["id"]]["search"]
        methods = dict(zip("ab", order(example), strict=True))
        counts[methods.get(chosen, chosen)] += 1
    return counts


def score() -> None:
    examples = read_examples(EXAMPLES_PATH)
    answers = read_answers(ANSWERS_PATH)
    if left := sum(example["id"] not in answers for example in examples):
        raise SystemExit(f"{left} of {len(examples)} examples have no answer yet. Finish them first.")
    counts = count_good(examples, answers)
    print("Which list has the more similar events?")
    print(f"  Search by meaning {counts['meaning']}, keyword search {counts['keyword']}")
    print(f"  Both are good {counts['both']}, neither {counts['neither']}\n")

    def count_yes(part: str, group: list[dict]) -> tuple[int, int]:
        return sum(answers[example["id"]][part] == "yes" for example in group), len(group)

    # "No other route" is easy to score, so it must not hide bad advice about real routes.
    parts = {
        "Similar events are good": (counts["meaning"] + counts["both"], len(examples)),
        "Summary is correct and useful": count_yes("summary", examples),
        "Route advice, with another route": count_yes("route", [e for e in examples if e["options"]]),
        "Route advice, no other route": count_yes("route", [e for e in examples if not e["options"]]),
    }
    for name, (good, total) in parts.items():
        if total:
            low, high = likely_range(good, total)
            result = "PASSED" if good >= NEEDED * total else "NOT PASSED"
            print(f"{name}: {good} of {total} (likely {low:.0%} to {high:.0%})  {result}")
    if counts["keyword"] > counts["meaning"]:
        print("\nKeyword search won more often. Use the simpler method.")
    notes = [(example["id"], answers[example["id"]]["note"]) for example in examples]
    for event_id, note in notes:
        if note:
            print(f"  {event_id}: {note}")


def main() -> None:
    match sys.argv[1:]:
        case ["prepare"]:
            prepare()
        case []:
            read()
        case ["score"]:
            score()
        case _:
            raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
