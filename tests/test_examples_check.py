import json
import threading
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from subway_delays import examples_check


def event(number):
    return {"id": number, "date": "2026-01-01", "minutes": 5, "text": "An alert", "link": "x"}


def example(number):
    return {
        "id": number,
        "text": "A new alert",
        "meaning": [event(1)],
        "keyword": [event(2)],
        "summary": "",
        "source": "",
    }


def test_the_page_hides_the_method_and_saves_answers(tmp_path):
    path = tmp_path / "answers.csv"

    def send(**changes):
        answer = {"id": 7, "search": "a", "summary": "yes", "route": "no", "note": " ok "} | changes
        body = json.dumps(answer).encode()
        return urlopen(Request(url + "/answer", body, {"Content-Type": "application/json"}))

    handler = examples_check.make_handler([example(7)], path)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"
        shown = json.load(urlopen(url + "/examples"))[0]
        assert not {"meaning", "keyword", "source"} & shown.keys()
        send()
        for wrong in ({"id": 8}, {"search": "meaning"}, {"route": ""}):
            with pytest.raises(HTTPError):
                send(**wrong)
        server.shutdown()

    assert examples_check.read_answers(path) == {
        7: {"search": "a", "summary": "yes", "route": "no", "note": "ok"}
    }


def test_the_two_lists_change_places():
    orders = {examples_check.order(example(number)) for number in range(20)}
    assert orders == {("meaning", "keyword"), ("keyword", "meaning")}


def test_count_good_finds_the_method_behind_each_list():
    examples = [example(number) for number in range(20)]
    answers = {
        item["id"]: {"search": "ab"[examples_check.order(item).index("meaning")]} for item in examples
    }
    counts = examples_check.count_good(examples, answers)
    assert (counts["meaning"], counts["keyword"]) == (20, 0)


def test_prepare_asks_only_for_missing_summaries(tmp_path):
    path = tmp_path / "examples.json"
    examples = [example(1), example(2)]
    replies = iter([("Good [1].", "gemini"), ("Simple.", "simple: limit"), ("Good [1].", "gemini")])

    def write(text, events):
        return next(replies)

    examples_check.add_summaries(examples, path, write, pause=0)
    examples_check.add_summaries(examples, path, write, pause=0)
    assert next(replies, None) is None
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert [item["source"] for item in saved] == ["gemini", "gemini"]
