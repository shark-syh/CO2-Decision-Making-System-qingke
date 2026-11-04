"""本地 Web 服务测试：快照、静态文件、目录穿越、SSE 推送。"""

from __future__ import annotations

import http.client
import json
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.protocol import Sample
from app.serial_source import SerialFeeder
from app.server import DataHub, is_simulated, load_mirror_samples, load_samples, start_server
from app.store import MirrorLog

SOURCE = {"kind": "replay", "name": "good_2h.csv", "simulated": True}


@pytest.fixture()
def hub_server():
    hub = DataHub(SOURCE)
    httpd, _, port = start_server(hub, 0)
    try:
        yield hub, port
    finally:
        httpd.shutdown()
        httpd.server_close()


def request(port: int, path: str) -> tuple[int, bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    connection.request("GET", path)
    response = connection.getresponse()
    body = response.read()
    connection.close()
    return response.status, body


def post_json(port: int, path: str, payload: dict) -> tuple[int, dict]:
    body = json.dumps(payload).encode("utf-8")
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    connection.request("POST", path, body=body, headers={"Content-Type": "application/json"})
    response = connection.getresponse()
    raw = response.read()
    connection.close()
    return response.status, json.loads(raw)


def sample(seq: int = 1, co2: int = 612) -> Sample:
    return Sample(
        ts=datetime(2026, 11, 3, 8, 0, 0),
        seq=seq,
        co2_ppm=co2,
        temp_c=21.4,
        rh_pct=48.2,
    )


def test_index_serves_the_dashboard(hub_server) -> None:
    _, port = hub_server
    status, body = request(port, "/")
    assert status == 200
    text = body.decode("utf-8")
    assert "教室通风" in text
    assert "vendor/gsap.min.js" in text


def test_markdown_backtick_after_root_redirects_to_dashboard(hub_server) -> None:
    _, port = hub_server
    status, _ = request(port, "/%60")
    assert status == 302

    status, body = request(port, "/")
    assert status == 200
    assert "教室通风" in body.decode("utf-8")


def test_api_state_starts_empty_and_then_has_sample(hub_server) -> None:
    hub, port = hub_server

    status, body = request(port, "/api/state")
    assert status == 200
    payload = json.loads(body)
    assert payload["samples"] == []
    assert payload["source"]["simulated"] is True

    hub.add_sample(sample())
    _, body = request(port, "/api/state")
    payload = json.loads(body)
    assert len(payload["samples"]) == 1
    assert payload["samples"][0]["co2"] == 612
    assert payload["stats"]["today_count"] == 1


def test_static_asset_is_served_with_no_store(hub_server) -> None:
    _, port = hub_server
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    connection.request("GET", "/main.css")
    response = connection.getresponse()
    assert response.status == 200
    assert response.getheader("Cache-Control") == "no-store"
    assert "text/css" in response.getheader("Content-Type")
    response.read()
    connection.close()


def test_path_traversal_is_blocked(hub_server) -> None:
    _, port = hub_server
    status, _ = request(port, "/../app/server.py")
    assert status == 404
    status, _ = request(port, "/%2e%2e/app/server.py")
    assert status in (404, 400)


def test_subscriber_count_tracks_open_pages() -> None:
    hub = DataHub(SOURCE)
    first = hub.subscribe()
    second = hub.subscribe()
    assert hub.subscriber_count() == 2

    hub.unsubscribe(first)
    assert hub.subscriber_count() == 1
    hub.unsubscribe(second)
    assert hub.subscriber_count() == 0


def test_sse_pushes_status_then_samples(hub_server) -> None:
    hub, port = hub_server
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    connection.request("GET", "/events")
    response = connection.getresponse()
    assert response.status == 200
    assert "text/event-stream" in response.getheader("Content-Type")

    def next_event() -> tuple[str, dict]:
        event = ""
        while True:
            line = response.fp.readline().decode("utf-8").rstrip("\r\n")
            if line.startswith("event:"):
                event = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                return event, json.loads(line.split(":", 1)[1].strip())
            elif line == "" and event:
                continue

    event, payload = next_event()
    assert event == "status"
    assert payload["status"]["state"] == "WAITING"

    hub.add_sample(sample(seq=1))
    event, payload = next_event()
    assert event == "sample"
    assert payload["sample"]["seq"] == 1
    assert payload["stats"]["today_count"] == 1
    connection.close()


def test_is_simulated_rules(tmp_path: Path) -> None:
    real = tmp_path / "20261103.csv"
    real.write_text("# fw=v0.1,boot=2026-11-03 07:58:12,dev=ESP32\n2026-11-03 08:00:00,600,21.0,45.0,1\n", encoding="utf-8")
    assert is_simulated(real) is False

    no_header = tmp_path / "plain.csv"
    no_header.write_text("2026-11-03 08:00:00,600,21.0,45.0,1\n", encoding="utf-8")
    assert is_simulated(no_header) is True

    sim = tmp_path / "SIM_20261103.csv"
    sim.write_text("# fw=v0.1\n", encoding="utf-8")
    assert is_simulated(sim) is True

    assert is_simulated(Path("tests/fixtures/good_2h.csv")) is True


def test_load_samples_reads_fixture() -> None:
    samples = load_samples(Path(__file__).parent / "fixtures" / "good_2h.csv")
    assert len(samples) == 120
    assert samples[0].seq == 1
    assert samples[-1].seq == 120


def test_ingest_line_adds_sample(hub_server) -> None:
    hub, _ = hub_server
    hub.ingest_line("2026-11-03 08:00:00,612,21.4,48.2,1")
    payload = hub.snapshot()
    assert len(payload["samples"]) == 1
    assert payload["status"]["state"] == "LIVE"


def test_ingest_bad_line_counts(hub_server) -> None:
    hub, _ = hub_server
    hub.ingest_line("2026-11-03 08:00:00,612,21.4,48.2")
    assert hub.bad_rows == 1
    assert hub.snapshot()["stats"]["bad_rows"] == 1


def test_ingest_error_line_then_recovery(hub_server) -> None:
    hub, _ = hub_server
    hub.ingest_line("2026-11-03 08:00:00,612,21.4,48.2,1")
    hub.ingest_line("# ERR code=SD_INIT")
    assert hub.snapshot()["status"]["state"] == "ERROR"

    hub.ingest_line("2026-11-03 08:01:00,620,21.4,48.1,2")
    assert hub.snapshot()["status"]["state"] == "LIVE"


def test_aux_port_is_reserved_and_visible() -> None:
    hub = DataHub({"kind": "serial", "name": "COM5", "simulated": False, "aux_port": "COM7"})
    assert hub.snapshot()["source"]["aux_port"] == "COM7"


class FakeSerial:
    def __init__(self, lines: list[bytes]) -> None:
        self.lines = list(lines)
        self.closed = False

    def readline(self) -> bytes:
        return self.lines.pop(0) if self.lines else b""

    def close(self) -> None:
        self.closed = True


def test_serial_feeder_ingests_and_stops() -> None:
    hub = DataHub({"kind": "serial", "name": "FAKE", "simulated": False, "aux_port": ""})
    device = FakeSerial(
        [
            b"2026-11-03 08:00:00,612,21.4,48.2,1\n",
            b"# ERR code=SD_INIT\n",
        ]
    )
    feeder = SerialFeeder("FAKE", hub, opener=lambda: device, idle_sleep=0.005, reconnect=0.05)
    feeder.start()

    deadline = time.monotonic() + 2
    while time.monotonic() < deadline and not hub.snapshot()["samples"]:
        time.sleep(0.01)

    feeder.stopped.set()
    feeder.join(1)

    assert not feeder.is_alive()
    assert len(hub.snapshot()["samples"]) == 1
    assert hub.snapshot()["status"]["state"] == "ERROR"
    assert device.closed


def test_state_exposes_settings_and_runtime_defaults(hub_server) -> None:
    _, port = hub_server
    _, body = request(port, "/api/state")
    payload = json.loads(body)
    assert payload["settings"]["warn_ppm"] == 1000
    assert payload["settings"]["alert_ppm"] == 2000
    assert payload["settings"]["baud"] == 115200
    assert payload["runtime"] == {}


def test_ports_endpoint_returns_a_list(hub_server) -> None:
    _, port = hub_server
    status, body = request(port, "/api/ports")
    assert status == 200
    payload = json.loads(body)
    assert isinstance(payload["ports"], list)
    for port_info in payload["ports"]:
        assert {"device", "description", "hwid"} <= set(port_info)


def test_post_settings_persists_and_updates_hub(hub_server, monkeypatch, tmp_path: Path) -> None:
    config = tmp_path / "config.ini"
    monkeypatch.setenv("VENT_CONFIG", str(config))
    hub, port = hub_server

    status, payload = post_json(port, "/api/settings", {"warn_ppm": 900, "alert_ppm": 1800})
    assert status == 200
    assert payload["saved"] is True
    assert payload["settings"]["warn_ppm"] == 900
    assert payload["settings"]["alert_ppm"] == 1800

    assert hub.snapshot()["settings"]["warn_ppm"] == 900
    text = config.read_text(encoding="utf-8")
    assert "warn_ppm = 900" in text
    assert "alert_ppm = 1800" in text


def test_post_settings_rejects_bad_thresholds(hub_server, monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("VENT_CONFIG", str(tmp_path / "config.ini"))
    _, port = hub_server

    status, payload = post_json(port, "/api/settings", {"warn_ppm": 2000, "alert_ppm": 1000})
    assert status == 400
    assert "阈值" in payload["error"]
    assert not (tmp_path / "config.ini").exists()


def test_hub_mirrors_raw_serial_lines(tmp_path: Path) -> None:
    log = MirrorLog(tmp_path, app_version="0.9", src="serial", port="COM5")
    hub = DataHub(
        {"kind": "serial", "name": "COM5", "simulated": False, "aux_port": ""},
        mirror=log,
    )

    hub.ingest_line("2026-11-03 08:00:00,612,21.4,48.2,1")
    hub.ingest_line("# ERR code=SD_INIT")
    hub.ingest_line("bad,line")

    path = next(tmp_path.glob("*.csv"))
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "# app=v0.9,src=serial,port=COM5"
    assert "2026-11-03 08:00:00,612,21.4,48.2,1" in lines
    assert "# ERR code=SD_INIT" in lines
    assert "bad,line" in lines
    assert hub.snapshot()["stats"]["bad_rows"] == 1


def test_mirror_failure_does_not_drop_samples() -> None:
    class BrokenLog:
        def write(self, line: str) -> None:
            raise OSError("disk full")

    hub = DataHub(SOURCE, mirror=BrokenLog())
    hub.ingest_line("2026-11-03 08:00:00,612,21.4,48.2,1")
    assert len(hub.snapshot()["samples"]) == 1
    assert hub.snapshot()["status"]["state"] == "LIVE"


def test_preload_restores_history_and_marks_old_data_stale(hub_server) -> None:
    hub, _ = hub_server
    old = Sample(
        ts=datetime.now() - timedelta(hours=2),
        seq=1,
        co2_ppm=612,
        temp_c=21.4,
        rh_pct=48.2,
    )
    assert hub.preload([old]) == 1
    payload = hub.snapshot()
    assert len(payload["samples"]) == 1
    assert payload["status"]["state"] == "STALE"


def test_preload_empty_is_noop(hub_server) -> None:
    hub, _ = hub_server
    assert hub.preload([]) == 0
    assert hub.snapshot()["samples"] == []


def test_load_mirror_samples_uses_latest_day(tmp_path: Path) -> None:
    (tmp_path / "20261102.csv").write_text(
        "# app=v0.9,src=serial,port=COM5\n2026-11-02 23:59:00,500,20.0,44.0,1\n",
        encoding="utf-8",
    )
    (tmp_path / "20261103.csv").write_text(
        "# app=v0.9,src=serial,port=COM5\n"
        "2026-11-03 08:00:00,612,21.4,48.2,1\n"
        "2026-11-03 08:01:00,620,21.4,48.1,2\n"
        "坏行\n",
        encoding="utf-8",
    )

    samples = load_mirror_samples(tmp_path)
    assert [item.seq for item in samples] == [1, 2]
    assert samples[-1].co2_ppm == 620
    assert len(load_mirror_samples(tmp_path, limit=1)) == 1
    assert load_mirror_samples(tmp_path, limit=0) == []


def test_load_mirror_samples_empty_directory(tmp_path: Path) -> None:
    assert load_mirror_samples(tmp_path) == []


def test_bundled_demo_is_marked_simulated() -> None:
    """打包用的样例必须带 SIM_ / fw=sim，不能把模拟数据当实测（D4）。"""
    demo = Path(__file__).resolve().parents[1] / "assets" / "demo" / "SIM_good_2h.csv"
    assert demo.is_file()
    assert is_simulated(demo) is True
    assert len(load_samples(demo)) == 120
