"""Read 100 events by hand and compare the end times with the text rule. This is the check for step 4.

Read:   uv run python -m subway_delays.end_check
Score:  uv run python -m subway_delays.end_check score
"""

import csv
import json
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path

import psycopg

from subway_delays.db import PROJECT_ROOT, connect
from subway_delays.history import DATA_CHECK_END

ANSWERS_PATH = PROJECT_ROOT / "checks" / "end_times.csv"
COLUMNS = ["event_id", "answer", "note"]
SAMPLE_SIZE = 100
NEEDED = 95
LONG_DELAY = 30  # minutes
PORT = 8765
NONE = "none"  # No alert says that the problem is fixed.
UNSURE = "unsure"

Answers = dict[int, dict[str, str]]


def pick_events(conn: psycopg.Connection, size: int = SAMPLE_SIZE) -> list[int]:
    """Pick random usable events. The hash gives the same events each time."""
    rows = conn.execute(
        """
        SELECT event_id FROM alert_events
        WHERE is_usable AND fixed_at <= %s::timestamptz
        ORDER BY md5(event_id || ' step 4')
        LIMIT %s
        """,
        (DATA_CHECK_END, size),
    )
    return [event_id for (event_id,) in rows]


def read_answers(path: Path) -> Answers:
    # utf-8-sig also accepts a file that Excel saved.
    with path.open(encoding="utf-8-sig", newline="") as file:
        return {
            int(row["event_id"]): {"answer": row["answer"], "note": row["note"]}
            for row in csv.DictReader(file)
        }


def write_answers(path: Path, answers: Answers) -> None:
    """The old file stays in place until the new file is complete."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".partial")
    with partial.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows({"event_id": event_id, **answer} for event_id, answer in answers.items())
    partial.replace(path)


def read_alerts(conn: psycopg.Connection, event_ids: list[int]) -> dict[int, list[dict]]:
    """Get all alerts of the events. This does not read the end time that the rule found."""
    events = {event_id: [] for event_id in event_ids}
    for event_id, alert_id, time, minutes, header, description in conn.execute(
        """
        SELECT
            event_id,
            alert_id,
            to_char(published_at AT TIME ZONE 'America/New_York', 'YYYY-MM-DD HH24:MI'),
            extract(epoch FROM published_at - first_value(published_at) OVER event)::float8 / 60,
            header,
            description
        FROM alert_history
        WHERE event_id = ANY(%s)
        WINDOW event AS (PARTITION BY event_id ORDER BY update_number)
        ORDER BY event_id, update_number
        """,
        (event_ids,),
    ):
        events[event_id].append(
            {
                "id": str(alert_id),
                "time": time,
                "minutes": minutes,
                "header": header,
                "description": description,
            }
        )
    return events


def make_handler(events: dict[int, list[dict]], path: Path) -> type[BaseHTTPRequestHandler]:
    page = files("subway_delays").joinpath("end_check.html").read_bytes()
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/":
                self.reply(200, page, "text/html; charset=utf-8")
            elif self.path == "/events":
                answers = read_answers(path)
                data = [
                    {"id": event_id, "alerts": alerts, **answers[event_id]}
                    for event_id, alerts in events.items()
                ]
                self.reply(200, json.dumps(data).encode())
            else:
                self.reply(404, b"{}")

        def do_POST(self) -> None:
            # Other web pages cannot send this content type without permission.
            if self.path != "/answer" or self.headers.get("Content-Type") != "application/json":
                self.reply(400, b"{}")
                return
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            choices = {NONE, UNSURE, *(alert["id"] for alert in events.get(data["id"], []))}
            if data["id"] not in events or data["answer"] not in choices:
                self.reply(400, b"{}")
                return
            try:
                with lock:
                    answers = read_answers(path)
                    answers[data["id"]] = {"answer": data["answer"], "note": data["note"].strip()}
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


def read(path: Path = ANSWERS_PATH) -> None:
    """Open the reading page. Each answer is saved at once."""
    with connect() as conn:
        if not path.exists():
            blank = {"answer": "", "note": ""}
            write_answers(path, {event_id: dict(blank) for event_id in pick_events(conn)})
        events = read_alerts(conn, list(read_answers(path)))

    with ThreadingHTTPServer(("127.0.0.1", PORT), make_handler(events, path)) as server:
        url = f"http://127.0.0.1:{PORT}"
        print(f"The page is open at {url}\nAnswers: {path}\nPress Ctrl+C to stop. You can continue later.")
        webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("Stopped. Your answers are saved.")


def likely_range(correct: int, total: int) -> tuple[float, float]:
    """Wilson 95% range: the share that is likely for all usable events, not only the sample."""
    z = 1.96
    share = correct / total
    middle = share + z**2 / (2 * total)
    spread = z * (share * (1 - share) / total + z**2 / (4 * total**2)) ** 0.5
    return (middle - spread) / (1 + z**2 / total), (middle + spread) / (1 + z**2 / total)


def compare(conn: psycopg.Connection, answers: Answers) -> list[dict]:
    """Return the events where the answer is not the end that the rule found."""
    rule = {
        event_id: (str(alert_id), minutes)
        for event_id, alert_id, minutes in conn.execute(
            "SELECT event_id, end_alert_id, minutes_to_fix FROM alert_events WHERE event_id = ANY(%s)",
            (list(answers),),
        )
    }
    alerts = read_alerts(conn, list(answers))
    differences = []
    for event_id, given in answers.items():
        rule_id, rule_minutes = rule[event_id]
        if given["answer"] == rule_id:
            continue
        minutes = {alert["id"]: alert["minutes"] for alert in alerts[event_id]}
        differences.append(
            {
                "event_id": event_id,
                "answer": given["answer"],
                "note": given["note"],
                "your_minutes": minutes.get(given["answer"]),
                "rule_minutes": rule_minutes,
            }
        )
    return differences


def score(path: Path = ANSWERS_PATH) -> None:
    if not path.exists():
        raise SystemExit("There are no answers yet. Run: uv run python -m subway_delays.end_check")
    answers = read_answers(path)
    left = sum(not given["answer"] for given in answers.values())
    if left:
        raise SystemExit(f"{left} of {len(answers)} events have no answer yet. Finish them first.")
    with connect() as conn:
        differences = compare(conn, answers)

    total = len(answers)
    correct = total - len(differences)
    low, high = likely_range(correct, total)
    print(f"Same end as the rule: {correct} of {total}")
    print(f"Likely share for all usable events: {low:.0%} to {high:.0%}")
    if differences:
        print("\nDifferent events (minutes from the first alert):")
    for item in differences:
        if item["your_minutes"] is None:
            yours = "not sure" if item["answer"] == UNSURE else "never fixed"
            changed = ""
        else:
            yours = f"{item['your_minutes']:.0f} min"
            is_changed = (item["your_minutes"] > LONG_DELAY) != (item["rule_minutes"] > LONG_DELAY)
            changed = "  changes the long delay label" if is_changed else ""
        note = f"  Note: {item['note']}" if item["note"] else ""
        print(f"  {item['event_id']}  you: {yours}, rule: {item['rule_minutes']:.0f} min{changed}{note}")

    # The plan asks for 95 of 100.
    if correct * SAMPLE_SIZE >= NEEDED * total:
        print(f"\nPASSED: at least {NEEDED}% are correct.")
    else:
        print(f"\nNOT PASSED: the plan needs at least {NEEDED}%.")


def main() -> None:
    match sys.argv[1:]:
        case []:
            read()
        case ["score"]:
            score()
        case _:
            raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
