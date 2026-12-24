import json
import threading
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from subway_delays import end_check, history

ALERTS = [
    "10,1,0,2026-01-01T08:00:00.000,delays,A,A trains are delayed while we remove a train.,",
    "11,1,1,2026-01-01T08:20:00.000,delays,A,A trains run with delays after we removed a train.,",
    "12,1,2,2026-01-01T08:40:00.000,delays,A,A trains run with delays after we removed a train.,",
    "20,2,0,2026-01-01T09:00:00.000,delays,L,L trains are delayed while we fix a signal.,",
    "21,2,1,2026-01-01T09:50:00.000,delays,L,L trains run with delays after we fixed a signal.,",
]


@pytest.fixture
def events(conn, tmp_path):
    path = tmp_path / "history.csv"
    path.write_text("\n".join([",".join(history.COLUMNS), *ALERTS]) + "\n", encoding="utf-8")
    history.load(conn, path)
    return conn


def test_compare_finds_only_the_different_events(events):
    assert sorted(end_check.pick_events(events)) == [1, 2]
    answers = {1: {"answer": "12", "note": "later"}, 2: {"answer": "21", "note": ""}}
    assert end_check.compare(events, answers) == [
        {"event_id": 1, "answer": "12", "note": "later", "your_minutes": 40.0, "rule_minutes": 20.0}
    ]
    answers[1]["answer"] = end_check.NONE
    assert end_check.compare(events, answers)[0]["your_minutes"] is None


def test_page_saves_answers_and_does_not_show_the_rule(events, tmp_path):
    path = tmp_path / "answers.csv"
    end_check.write_answers(path, {i: {"answer": "", "note": ""} for i in (1, 2)})
    handler = end_check.make_handler(end_check.read_alerts(events, [1, 2]), path)

    def send(answer):
        body = json.dumps({"id": 1, "answer": answer, "note": 'a "quoted", note'}).encode()
        return urlopen(Request(url + "/answer", body, {"Content-Type": "application/json"}))

    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"
        shown = json.load(urlopen(url + "/events"))
        assert shown[0].keys() == {"id", "alerts", "answer", "note"}
        assert shown[0]["alerts"][0].keys() == {"id", "time", "minutes", "header", "description"}
        send("11")
        with pytest.raises(HTTPError):
            send("21")  # This alert is from a different event.
        server.shutdown()

    assert end_check.read_answers(path) == {
        1: {"answer": "11", "note": 'a "quoted", note'},
        2: {"answer": "", "note": ""},
    }


def test_likely_range():
    low, high = end_check.likely_range(95, 100)
    assert (round(low, 3), round(high, 3)) == (0.888, 0.978)
