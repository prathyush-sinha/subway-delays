import gzip
import io
import tarfile
from datetime import date

from subway_delays import train_files

DAY = date(2026, 9, 1)


def make_archive() -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:xz") as tar:
        for table in train_files.TABLES:
            text = f"trip_uid\n{table}\n".encode()
            info = tarfile.TarInfo(f"subwaydatanyc_{DAY}_{table}.csv")
            info.size = len(text)
            tar.addfile(info, io.BytesIO(text))
    return buffer.getvalue()


def test_download_saves_each_day_one_time(monkeypatch, tmp_path):
    class Response:
        content = make_archive()

        def raise_for_status(self):
            pass

    calls = []
    monkeypatch.setattr(
        train_files.requests.Session, "get", lambda self, url, **kwargs: calls.append(url) or Response()
    )
    assert train_files.download(DAY, DAY, tmp_path) == (1, len(Response.content))
    assert train_files.download(DAY, DAY, tmp_path) == (0, 0)
    assert calls == ["https://subwaydata.nyc/data/subwaydatanyc_2026-09-01_csv.tar.xz"]
    path = tmp_path / "trips" / "day=2026-09-01" / "trips.csv.gz"
    assert gzip.open(path, "rt").read() == "trip_uid\ntrips\n"
    assert not list(tmp_path.rglob("*.partial"))
