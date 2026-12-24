import pytest

from subway_delays import history

HEADER = ",".join(history.COLUMNS) + "\n"
ROWS = (
    '10,1,0,2026-01-01T08:00:00.000,delays,A,"A trains are delayed","Line one\nLine two"\n'
    '11,1,1,2026-01-01T08:20:00.000,delays,A,"A trains run again",\n'
    '12,2,0,2026-01-01T09:00:00.000,delays,"C | E","C, E trains are delayed",\n'
)


class FakeResponse:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size):
        yield (HEADER + ROWS).encode()


@pytest.fixture
def fake_mta(monkeypatch):
    monkeypatch.setattr(history.requests.Session, "get", lambda *args, **kwargs: FakeResponse())


def test_download_counts_alerts_and_events(fake_mta, monkeypatch, tmp_path):
    monkeypatch.setattr(history, "count_online", lambda: (3, 2))
    path = tmp_path / "data" / "history.csv"
    assert history.download(path) == (3, 2)
    assert path.read_text(encoding="utf-8") == HEADER + ROWS


def test_incomplete_download_keeps_the_old_file(fake_mta, monkeypatch, tmp_path):
    monkeypatch.setattr(history, "count_online", lambda: (4, 2))
    path = tmp_path / "history.csv"
    path.write_text("old file", encoding="utf-8")
    with pytest.raises(RuntimeError):
        history.download(path)
    assert path.read_text(encoding="utf-8") == "old file"


def test_load_finds_the_start_and_the_end_of_an_event(conn, tmp_path):
    path = tmp_path / "history.csv"
    path.write_text(
        HEADER
        + "10,1,0,2026-01-01T08:00:00.000,delays,C | E,C E trains are delayed while we remove a train.,\n"
        + "11,1,1,2026-01-01T08:20:00.000,delays,C | E,C E trains are delayed while we remove a train.,\n"
        + "12,1,2,2026-01-01T08:45:00.000,delays,C | E,C E trains run with delays after we removed a train.,\n"
        + "13,1,3,2026-01-01T09:30:00.000,delays,C | E,C E trains run with delays after we removed a train.,\n"
        + "14,2,0,2026-01-01T10:00:00.000,delays,L,L trains are delayed due to a signal problem.,\n"
        + "15,3,0,2026-01-01T11:00:00.000,planned-work,A,A trains are rerouted due to work.,\n"
        + "16,3,1,2026-01-01T11:30:00.000,planned-work,A,A trains run normally after work ended.,\n",
        encoding="utf-8",
    )
    history.load(conn, path)
    history.load(conn, path)  # A second load must not add the rows again.

    rows = conn.execute(
        """
        SELECT event_id, routes, alert_count, end_alert_id, minutes_to_fix, is_usable
        FROM alert_events ORDER BY event_id
        """
    ).fetchall()
    assert rows == [
        (1, ["C", "E"], 4, 12, 45.0, True),  # the first "fixed" alert is the end, not the last alert
        (2, ["L"], 1, None, None, False),  # no "fixed" alert
        (3, ["A"], 2, 16, 30.0, False),  # planned work
    ]
    assert history.count_database(conn, "2026-01-01 08:30 America/New_York") == {
        "alerts": 2,
        "events": 1,
        "usable events": 0,
    }
