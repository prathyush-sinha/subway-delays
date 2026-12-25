from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from subway_delays import history, live, models, service, training_table, web_app
from subway_delays.feeds import ALERTS, Snapshot
from subway_delays.saved_model import SavedModel
from subway_delays.store import save

START = datetime(2026, 1, 1, 13, tzinfo=UTC)  # 8 AM in New York
MINUTE = timedelta(minutes=1)
SIGNAL = "[C][E] trains are delayed while we fix a signal."
FIXED = "[C][E] trains run with delays after we fixed a signal."


def alert(event_id, header, start, *, updated=0, routes=("C", "E"), kind="Delays", part=26, description=""):
    return {
        "alert_id": f"lmm:alert:{event_id}:{part}",
        "content_hash": f"{header}{updated}{kind}",
        "event_id": str(event_id),
        "alert_type": kind,
        "routes": list(routes),
        "header": header,
        "description": description,
        "created_at": START + start * MINUTE,
        "updated_at": START + (start + updated) * MINUTE,
        "raw": "{}",
    }


def poll(conn, minute, *alerts):
    time = START + minute * MINUTE
    save(conn, Snapshot(ALERTS, time, time, list(alerts)))


@pytest.fixture
def db(conn):
    live.prepare(conn)
    return conn


class FakeModel:
    """The chance is 0.8 for a signal problem and 0.1 for the others."""

    statuses = ["delays", "reroute | part-suspended"]
    info = {"version": "test"}

    def predict(self, events):
        chance = np.where(events["text"].str.contains("signal"), 0.8, 0.1)
        return chance, chance / 2, pd.DataFrame({"cause": "signal", "text": events["text"]})


def test_live_events_give_the_same_inputs_as_the_history(db, tmp_path):
    path = tmp_path / "history.csv"
    path.write_text(
        ",".join(history.COLUMNS) + "\n"
        "1,1,0,2026-01-01T08:00:00.000,delays,L,L trains are delayed due to a switch problem.,\n"
        "2,1,1,2026-01-01T08:40:00.000,delays,L,L trains run with delays after we fixed a switch.,\n"
        "3,2,0,2026-01-01T08:20:00.000,delays,C | E,C E trains are delayed while we fix a signal.,"
        '"Take the A.\nPlanned Work Reminder: no B"\n'
        "4,2,1,2026-01-01T08:30:00.000,delays,C | E,C E trains run with delays after we fixed a signal.,\n",
        encoding="utf-8",
    )
    history.load(db, path)
    past = training_table.load_table(db).drop(columns="long_delay")

    switch = alert(1, "[L] trains are delayed due to a switch problem.", 0, routes=["L"])
    signal = alert(2, SIGNAL, 20, description="Take the [A].\nPlanned Work Reminder: no [B]")
    poll(db, 1, switch)
    poll(db, 21, switch, signal)
    events = live.load_events(db, START - MINUTE)
    saved = SavedModel(FakeModel(), FakeModel(), ["delays"], {})
    _, _, inputs = saved.predict(live.model_inputs(events))
    columns = [*models.NUMBERS, *models.CATEGORIES, "text"]
    pd.testing.assert_frame_equal(inputs[columns], past[columns], check_dtype=False)


def test_parts_of_one_event_are_one_event(db):
    poll(
        db,
        1,
        alert(1, SIGNAL, 0, routes=["C"], kind="Part Suspended", part=34),
        alert(1, SIGNAL, 0, routes=["A", "E"], kind="Reroute", part=32),
    )
    [event] = live.load_events(db, START - MINUTE)
    assert event["routes"] == ["A", "C", "E"]
    saved = SavedModel(None, None, FakeModel.statuses, {})
    assert saved.past_status(event["statuses"]) == "reroute | part-suspended"
    assert saved.past_status(["new"]) == "new"


def test_each_problem_gets_one_prediction_that_never_changes(db):
    planned = alert(3, SIGNAL, 0, kind="Planned - Reroute")
    poll(db, 1, alert(1, SIGNAL, 0), alert(2, FIXED, 0), planned)
    now = START + 2 * MINUTE
    assert live.predict_new(db, FakeModel(), live_since=START, now=now) == 1
    poll(db, 5, alert(1, "[C][E] trains are delayed while we help a person.", 0, updated=4))
    assert live.predict_new(db, FakeModel(), live_since=START, now=now) == 0
    rows = db.execute(
        "SELECT event_id, chance, saw_first_alert, is_live, alert_seen_at FROM live_predictions"
    ).fetchall()
    assert rows == [(1, 0.8, True, True, START + MINUTE)]


def test_an_event_from_before_the_start_is_not_live(db):
    poll(db, 5, alert(1, SIGNAL, 0, updated=3))
    live.predict_new(db, FakeModel(), live_since=START + 10 * MINUTE, now=START + 10 * MINUTE)
    row = db.execute("SELECT saw_first_alert, is_live FROM live_predictions").fetchone()
    assert row == (False, False)
    assert live.live_numbers(db)["live_predictions"] == 0


def test_status_and_length(db):
    active, fixed = alert(1, SIGNAL, 0), alert(2, SIGNAL, 0)
    removed = alert(3, "[L] trains are delayed due to a door problem.", 0, routes=["L"])
    poll(db, 1, active, fixed, removed)
    live.predict_new(db, FakeModel(), START, START + 2 * MINUTE)
    poll(db, 10, active, alert(2, FIXED, 0, updated=9))
    poll(db, 40, active)
    events = live.current_events(db, START + 40 * MINUTE)
    found = {e["event_id"]: (e["status"], e["minutes"], e["is_long"]) for e in events}
    assert found == {1: ("active", 40, True), 2: ("fixed", 9, False), 3: ("ended", 1, False)}
    assert events[0]["event_id"] == 1  # active events come first
    later = live.current_events(db, START + 200 * MINUTE)
    assert [e["event_id"] for e in later] == [1]


def test_saved_model_gives_the_same_chances(tmp_path):
    random = np.random.default_rng(0)
    cause = random.choice(["signal", "door"], 400)
    past = pd.DataFrame(
        {
            "started_at": pd.date_range("2026-01-01", periods=400, freq="3h", tz="America/New_York"),
            "routes": [["A"], ["L"]] * 200,
            "status": "delays",
            "text": [f"Trains are delayed due to a {name} problem." for name in cause],
            "recent_events": 0,
            "long_delay": random.random(400) < np.where(cause == "signal", 0.7, 0.1),
        }
    )
    new = past.drop(columns=["long_delay", "status"]).assign(statuses=[["delays"]] * 400)
    table = training_table.add_inputs(past)
    saved = SavedModel(models.TextModel(table), models.SimpleRule(table), ["delays"], {"version": "x"})
    saved.save(tmp_path)
    before, after = saved.predict(new), SavedModel.load(tmp_path).predict(new)
    np.testing.assert_array_equal(before[0], after[0])
    np.testing.assert_array_equal(before[1], after[1])


def test_typed_alert_loses_its_brackets(db, monkeypatch):
    class SameConnection:
        __enter__ = lambda self: db  # noqa: E731
        __exit__ = lambda self, *args: None  # noqa: E731

    seen = []
    monkeypatch.setattr(service, "connect", SameConnection)
    monkeypatch.setattr(service, "find_similar", lambda conn, embed, text, *args: seen.append(text) or [])
    state = SimpleNamespace(saved=FakeModel(), embed=None)
    request = SimpleNamespace(app=SimpleNamespace(state=state))
    answer = service.predict(service.Alert(text=SIGNAL, lines=["E", "C"]), request)
    assert seen == ["C E trains are delayed while we fix a signal."]
    assert (answer["chance"], answer["similar"]["counted"]) == (0.8, 0)


def run_web_app(monkeypatch, answers):
    monkeypatch.setattr(web_app, "get", lambda path: answers[path])

    def script():
        from subway_delays.web_app import live_page

        live_page()

    return AppTest.from_function(script).run(timeout=20)


def test_web_app_warns_about_old_data(monkeypatch):
    data = {"is_fresh": False, "last_poll": "2026-01-01T13:00:00+00:00", "events": []}
    page = run_web_app(monkeypatch, {"/live": data})
    assert not page.exception
    assert "This data is old" in page.warning[0].value


def test_web_app_makes_alert_text_safe():
    assert "<script>" not in web_app.line_labels(["<script>"])
