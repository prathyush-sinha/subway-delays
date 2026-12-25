from datetime import timedelta

import numpy as np
import pandas as pd
import pytest

from subway_delays import live, live_score
from subway_delays.feeds import ALERTS, Snapshot
from subway_delays.live_score import END, LONGEST, SCORE_FROM, START, LiveTest
from subway_delays.store import save

MINUTE = timedelta(minutes=1)
SIGNAL = "[C][E] trains are delayed while we fix a signal."
FIXED = "[C][E] trains run with delays after we fixed a signal."


def alert(event_id, header, start, updated=0):
    return {
        "alert_id": f"lmm:alert:{event_id}:26",
        "content_hash": f"{header}{updated}",
        "event_id": str(event_id),
        "alert_type": "Delays",
        "routes": ["C", "E"],
        "header": header,
        "description": "",
        "created_at": START + start * MINUTE,
        "updated_at": START + (start + updated) * MINUTE,
        "raw": "{}",
    }


def poll(conn, minute, *alerts):
    time = START + minute * MINUTE
    save(conn, Snapshot(ALERTS, time, time, list(alerts)))


def predict(conn, event_id, chance=0.7, version="a", saw_first_alert=True):
    conn.execute(
        """
        INSERT INTO live_predictions (event_id, model_version, chance, rule_chance, cause,
            recent_events, text, saw_first_alert, alert_seen_at, is_live)
        VALUES (%s, %s, %s, 0.2, 'signal', 0, '', %s, now(), true)
        """,
        (event_id, version, chance, saw_first_alert),
    )


@pytest.fixture
def db(conn):
    live.prepare(conn)
    return conn


def test_each_problem_is_counted_one_time(db):
    end = (END - START) / MINUTE
    poll(db, 1, *(alert(n, SIGNAL, 0) for n in range(1, 7)), alert(7, SIGNAL, -5), alert(8, SIGNAL, end))
    poll(db, 40, alert(1, FIXED, 0, updated=30), alert(2, FIXED, 0, updated=31))
    poll(db, 41, alert(3, FIXED, 0, updated=0.5), alert(5, FIXED, 0, updated=20))
    for event_id in (1, 2, 3, 4, 7, 8):
        predict(db, event_id)
    predict(db, 5, saw_first_alert=False)

    test = live_score.load_test(db, START + 60 * MINUTE)
    assert test.counts == {
        "usable": 2,
        "not finished": 1,  # 4
        "no 'fixed' alert": 1,  # 3 was fixed in less than one minute
        "first alert missed": 1,  # 5
        "no prediction": 1,  # 6
    }
    # 30 minutes is not a long delay. More than 30 is.
    assert test.events[["event_id", "long_delay"]].to_numpy().tolist() == [[1, False], [2, True]]
    later = live_score.load_test(db, START + LONGEST + MINUTE)
    assert (later.counts["not finished"], later.counts["no 'fixed' alert"]) == (0, 2)


def test_gaps_in_the_recording(db):
    for minute in (0, 1, 50, 51):
        poll(db, minute)
    gaps = live_score.recording_gaps(db, START + 60 * MINUTE)
    assert gaps == [(START + MINUTE, START + 50 * MINUTE)]


def example(chance_is_good=True):
    random = np.random.default_rng(0)
    actual = random.random(1200) < 0.25
    good = np.clip(0.25 + 0.3 * actual + random.normal(0, 0.15, 1200), 0.01, 0.99)
    weak = np.clip(0.25 + 0.05 * actual + random.normal(0, 0.15, 1200), 0.01, 0.99)
    chance, rule = (good, weak) if chance_is_good else (weak, good)
    return pd.DataFrame(
        {
            "event_id": range(1200),
            "started_at": pd.date_range(START, END, periods=1200),
            "chance": chance,
            "rule_chance": rule,
            "minutes": np.where(actual, 45.0, 10.0),
            "long_delay": actual,
        }
    )


def test_scores_stay_hidden_before_the_end(capsys, tmp_path):
    test = LiveTest(example(), {"usable": 1200}, ["a", "b"])
    path = tmp_path / "score.csv"
    live_score.report(test, [], SCORE_FROM - MINUTE, path)
    text = capsys.readouterr().out
    assert "stay hidden" in text and "more than one model" in text
    assert "AUC" not in text and "Long delays" not in text and not path.exists()


@pytest.mark.parametrize("good, result", [(True, "\nPASSED"), (False, "\nNOT PASSED")])
def test_scores_at_the_end(capsys, tmp_path, good, result):
    path = tmp_path / "score.csv"
    live_score.report(LiveTest(example(good), {"usable": 1200}, ["a"]), [], SCORE_FROM, path)
    assert result in capsys.readouterr().out
    assert len(pd.read_csv(path)) == 1200


def test_the_limit_needs_both_parts():
    assert live_score.passed(live_score.AUC_LIMIT, 0.001)
    assert not live_score.passed(live_score.AUC_LIMIT - 0.001, 0.02)
    assert not live_score.passed(0.9, 0)
