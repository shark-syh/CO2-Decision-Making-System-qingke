"""缓冲与镜像日志测试：容量、空值、按天分文件、表头只写一次。"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.protocol import Sample
from app.store import MirrorLog, SampleStore

BASE = datetime(2026, 11, 3, 8, 0, 0)


def make_sample(index: int, **overrides) -> Sample:
    values = {
        "ts": BASE + timedelta(minutes=index),
        "seq": index + 1,
        "co2_ppm": 600 + index,
        "temp_c": 21.0,
        "rh_pct": 45.0,
    }
    values.update(overrides)
    return Sample(**values)


def test_capacity_drops_oldest() -> None:
    store = SampleStore(capacity=2)
    for index in range(3):
        store.add(make_sample(index))

    assert len(store) == 2
    assert store.latest is not None and store.latest.seq == 3
    assert [sample.seq for sample in store] == [2, 3]


def test_invalid_capacity_rejected() -> None:
    with pytest.raises(ValueError):
        SampleStore(capacity=0)


def test_since_returns_tail() -> None:
    store = SampleStore()
    for index in range(5):
        store.add(make_sample(index))
    assert [sample.seq for sample in store.since(BASE + timedelta(minutes=3))] == [4, 5]


def test_series_keeps_gaps_as_none() -> None:
    store = SampleStore()
    store.add(make_sample(0, co2_ppm=None))
    store.add(make_sample(1, temp_c=None))

    times, co2 = store.series("co2_ppm")
    assert len(times) == 2
    assert co2 == [None, 601.0]

    _, temp = store.series("temp_c")
    assert temp == [21.0, None]

    with pytest.raises(ValueError):
        store.series("seq")


def test_clear() -> None:
    store = SampleStore()
    store.add(make_sample(0))
    store.clear()
    assert len(store) == 0
    assert store.latest is None
    assert not store


def test_mirror_log_writes_header_once_per_day(tmp_path) -> None:
    log = MirrorLog(tmp_path / "logs", app_version="0.9", src="serial", port="COM5")

    log.write("2026-11-03 08:00:00,600,21.0,45.0,1", now=BASE)
    log.write("2026-11-03 08:01:00,610,21.0,45.0,2", now=BASE + timedelta(minutes=1))

    path = tmp_path / "logs" / "20261103.csv"
    assert path.exists()
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "# app=v0.9,src=serial,port=COM5"
    assert lines[1:] == [
        "2026-11-03 08:00:00,600,21.0,45.0,1",
        "2026-11-03 08:01:00,610,21.0,45.0,2",
    ]
    assert not path.read_bytes().startswith(b"\xef\xbb\xbf")


def test_mirror_log_starts_new_file_next_day(tmp_path) -> None:
    log = MirrorLog(tmp_path / "logs")
    log.write("2026-11-03 23:59:00,600,21.0,45.0,1", now=datetime(2026, 11, 3, 23, 59))
    log.write("2026-11-04 00:00:00,590,21.0,45.0,2", now=datetime(2026, 11, 4, 0, 0))

    assert (tmp_path / "logs" / "20261103.csv").exists()
    assert (tmp_path / "logs" / "20261104.csv").exists()


def test_mirror_log_strips_crlf_and_skips_blank(tmp_path) -> None:
    log = MirrorLog(tmp_path / "logs")
    assert log.write("\r\n", now=BASE) is None
    assert log.write("2026-11-03 08:00:00,600,21.0,45.0,1\r\n", now=BASE) is not None

    content = (tmp_path / "logs" / "20261103.csv").read_text(encoding="utf-8")
    assert "1\r" not in content
    assert content.endswith("1\n")
