from datetime import UTC, datetime

import pytest

from subway_delays import summary
from subway_delays.similar import PastEvent

START = datetime(2026, 1, 1, tzinfo=UTC)
EVENTS = [
    PastEvent(1, START, ["A"], "A trains are delayed at 125 St.", 12.4, 0.9),
    PastEvent(2, START, ["4"], "4 trains are delayed.", 45, 0.8),
]
GOOD = "One event at 125 St took 12 minutes [1]. The 4 train event took 45 minutes [2]."


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        (GOOD, None),
        ("Both events were short [1, 2].", None),
        ("One event took 12 minutes.", "no event number"),
        ("One event took 12 minutes [3].", "unknown event"),
        ("One event took 13 minutes [1].", "numbers that are not in the events: 13"),
        ("There were 2 events [1][2].", "numbers that are not in the events: 2"),
    ],
)
def test_find_problems(text, problem):
    problems = summary.find_problems(text, summary.make_prompt("An alert", EVENTS), len(EVENTS))
    assert problems == [] if problem is None else problem in problems[0]


def test_a_bad_answer_gets_a_second_try():
    answers = iter(["It took 99 minutes [1].", GOOD])
    assert summary.summarize("An alert", EVENTS, lambda prompt: next(answers)) == (GOOD, "gemini")


def test_the_simple_text_replaces_two_bad_answers():
    text, source = summary.summarize("An alert", EVENTS, lambda prompt: "It took 99 minutes [1].")
    assert text.startswith("The 2 most similar events took 12 to 45 minutes.")
    assert source.startswith("simple") and "99" in source


class FakeResponse:
    def __init__(self, status, data):
        self.status_code, self.ok, self.data, self.text = status, status < 400, data, str(data)

    def json(self):
        return self.data


def answer(text, reason="STOP"):
    return {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": reason}]}


def test_gemini_waits_after_a_limit(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test key")
    waits = []
    monkeypatch.setattr(summary.time, "sleep", waits.append)
    replies = iter([FakeResponse(429, {}), FakeResponse(200, answer("Hello\nyou"))])
    sent = []
    monkeypatch.setattr(
        summary.requests, "post", lambda url, **values: sent.append((url, values)) or next(replies)
    )
    assert summary.ask_gemini("a prompt") == "Hello you"
    assert waits == [10]
    assert "test key" not in sent[0][0] and sent[0][1]["headers"]["x-goog-api-key"] == "test key"


def test_gemini_does_not_try_again_after_a_wrong_key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "wrong")
    monkeypatch.setattr(summary.requests, "post", lambda url, **values: FakeResponse(400, "bad key"))
    with pytest.raises(summary.SummaryError, match="400"):
        summary.ask_gemini("a prompt")


@pytest.mark.parametrize("data", [{}, {"candidates": []}, answer("Half", "MAX_TOKENS")])
def test_empty_or_short_answers_are_errors(data):
    with pytest.raises(summary.SummaryError):
        summary.read_answer(data)
