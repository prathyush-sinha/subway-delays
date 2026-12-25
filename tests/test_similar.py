from datetime import UTC, datetime

import numpy as np
import pytest

from subway_delays import history, similar
from subway_delays.embeddings import SIZE

ALERTS = [
    "10,1,0,2026-01-01T08:00:00.000,delays,A,A trains are delayed while we fix a signal.,",
    "11,1,1,2026-01-01T08:20:00.000,delays,A,A trains run with delays after we fixed a signal.,",
    "20,2,0,2026-01-01T09:00:00.000,delays,L,L trains are delayed while we fix a signal.,",
    "21,2,1,2026-01-01T09:50:00.000,delays,L,L trains run with delays after we fixed a signal.,",
    "30,3,0,2026-01-01T10:00:00.000,delays,A,A trains are delayed while EMS helps a person.,",
    "31,3,1,2026-01-01T10:10:00.000,delays,A,A trains run with delays after EMS helped a person.,",
    "40,4,0,2026-01-01T12:00:00.000,delays,A,A trains are delayed due to a signal problem.,",
]


def fake_embed(texts):
    """Two meanings: signal and medical."""
    vectors = np.zeros((len(texts), SIZE), dtype=np.float32)
    for vector, text in zip(vectors, texts, strict=True):
        vector[0 if "signal" in text else 1] = 1
    return vectors


@pytest.fixture
def events(conn, tmp_path, monkeypatch):
    # The type "vector" of pgvector is in the schema "public". New tables still go to the test schema.
    conn.execute("SET LOCAL search_path TO recorder_test, public")
    monkeypatch.setattr(conn, "commit", lambda: None)  # The rollback must remove the test tables.
    path = tmp_path / "history.csv"
    path.write_text("\n".join([",".join(history.COLUMNS), *ALERTS]) + "\n", encoding="utf-8")
    history.load(conn, path)
    return conn


def test_build_adds_only_new_usable_events(events):
    assert similar.build(events, fake_embed) == 3  # Event 4 has no end.
    assert similar.build(events, fake_embed) == 0


def test_search_uses_meaning_then_line_and_only_finished_events(events):
    similar.build(events, fake_embed)

    def find(hour, minute=0):
        now = datetime(2026, 1, 1, hour + 5, minute, tzinfo=UTC)  # New York time + 5 hours
        found = similar.find_similar(events, fake_embed, "a signal problem", ["L"], now)
        return [event.event_id for event in found]

    assert find(12) == [2, 1, 3]
    assert find(9, 30) == [1]  # Event 2 was not over yet.


def test_usual_length(events):
    similar.build(events, fake_embed)
    now = datetime(2026, 1, 2, tzinfo=UTC)
    found = similar.find_similar(events, fake_embed, "a signal problem", [], now)
    assert similar.usual_length(found) == (20, 1)


def test_alert_text_removes_the_planned_work_reminder():
    assert similar.alert_text("A  trains", "Delays\nPlanned Work Reminder: x\ny") == "A trains Delays"
