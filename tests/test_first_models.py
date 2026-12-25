import numpy as np
import pandas as pd
import pytest

from subway_delays import compare, history, models, scoring, training_table


@pytest.fixture
def events():
    """Signal problems are often long. Door problems are short."""
    random = np.random.default_rng(0)
    size = 600
    cause = random.choice(["signal", "door"], size)
    return pd.DataFrame(
        {
            "event_id": range(size),
            "started_at": pd.date_range("2024-06-01", periods=size, freq="12h", tz="America/New_York"),
            "status": "delays",
            "text": [f"A trains are delayed due to a {name} problem." for name in cause],
            "recent_events": random.integers(0, 5, size),
            "long_delay": random.random(size) < np.where(cause == "signal", 0.7, 0.1),
            "cause": cause,
            "line": random.choice(["A", "L"], size),
            "line_count": 1,
            "both_directions": False,
            "hour": random.integers(0, 24, size),
            "weekday": random.integers(0, 7, size),
            "month": random.integers(1, 13, size),
        }
    )


def test_table_uses_the_first_alert_only(conn, tmp_path):
    path = tmp_path / "history.csv"
    path.write_text(
        ",".join(history.COLUMNS) + "\n"
        "10,1,0,2026-01-01T00:10:00.000,delays,C | E,C E trains are delayed due to a signal problem.,"
        "Planned Work Reminder: no A trains\n"
        "11,1,1,2026-01-01T00:45:00.000,delays,A,A trains run with delays after NYPD helped.,\n"
        "12,2,0,2026-01-01T00:20:00.000,delays,L,L trains are delayed due to a switch problem.,\n"
        "13,3,0,2026-01-01T00:30:00.000,delays,G,G trains are delayed while we fix a door.,\n"
        "14,3,1,2026-01-01T00:40:00.000,delays,G,G trains run with delays after we fixed a door.,\n",
        encoding="utf-8",
    )
    history.load(conn, path)
    table = training_table.load_table(conn).set_index("event_id")
    assert list(table.index) == [1, 3]  # event 2 has no end
    first = table.loc[1]
    assert first["text"] == "C E trains are delayed due to a signal problem."
    assert (first["cause"], first["line"], first["line_count"], first["hour"]) == ("signal", "C", 2, 0)
    assert list(table["recent_events"]) == [0, 2]  # event 2 still counts as recent
    assert list(table["long_delay"]) == [True, False]
    assert not {"minutes_to_fix", "fixed_at", "alert_count"} & set(table.columns)


def test_split_uses_the_new_york_year():
    times = pd.to_datetime(["2025-01-01 04:30", "2025-01-01 05:30"], utc=True)
    table = pd.DataFrame({"started_at": times.tz_convert("America/New_York")})
    past, new = training_table.split(table, 2025)
    assert (list(past.index), list(new.index)) == ([0], [1])


def test_model_does_not_get_the_answers(events):
    def look(past, new):
        assert "long_delay" in past and "long_delay" not in new
        return np.zeros(len(new))

    compare.predict(look, events[:400], events[400:])


@pytest.mark.parametrize("wrong", [[0.5], [np.nan] * 200, [1.5] * 200])
def test_wrong_chances_give_an_error(events, wrong):
    with pytest.raises(ValueError):
        compare.predict(fixed_model(wrong), events[:400], events[400:])


def fixed_model(chances):
    def model(past, new):
        return chances

    return model


def test_gain_is_clear_for_a_better_model_and_zero_for_the_same_model(events):
    actual = events["long_delay"].to_numpy()
    good = np.where(events["cause"] == "signal", 0.7, 0.1)
    same = np.full(len(events), 0.4)
    gain, low, high = scoring.auc_gain(actual, same, good, events["started_at"], rounds=100)
    assert 0 < low < gain < high
    assert scoring.auc_gain(actual, good, good, events["started_at"], rounds=100) == (0, 0, 0)


@pytest.mark.parametrize("model", [models.simple_rule, *models.MODELS.values()])
def test_models_learn_and_accept_new_values(events, model):
    past, new = events[:400], events[400:].copy()
    new.loc[new.index[0], ["cause", "line"]] = ["bridge", "Z"]  # not in the past events
    chance = compare.predict(model, past, new)
    signal = (new["cause"] == "signal").to_numpy()
    assert chance[signal].mean() > chance[~signal].mean() + 0.2


def test_simple_rule_mixes_small_pairs_with_the_cause():
    past = pd.DataFrame(
        {
            "cause": ["signal"] * 40,
            "line": ["A"] * 30 + ["L"] * 10,
            "long_delay": [True] * 30 + [False] * 10,
        }
    )
    new = pd.DataFrame({"cause": ["signal", "signal", "fire"], "line": ["A", "Z", "A"]})
    # The rate of the cause is 0.75. The A has 30 long delays in 30 events.
    expected = [(30 + 30 * 0.75) / 60, 0.75, 0.75]
    assert models.simple_rule(past, new) == pytest.approx(expected)
