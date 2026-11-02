"""本地 Web 服务 + 数据中枢。

浏览器打开 ``http://127.0.0.1:<port>/`` 看主页面；桌面浮层从同一个 :class:`DataHub` 取数。
只用标准库（http.server + SSE），打包进 exe 不增加依赖，也不需要 WebView2/WebEngine。

    python -m app.server --replay tests/fixtures/good_2h.csv --open
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import queue
import sys
import threading
import time
import webbrowser
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterable

from app.protocol import Sample, error_code, parse_line
from app.serial_source import SerialFeeder
from app.status import StatusMachine
from app.store import SampleStore

WEB_ROOT = Path(__file__).resolve().parent / "web"

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


def sample_payload(sample: Sample) -> dict:
    return {
        "ts": sample.ts.strftime("%Y-%m-%d %H:%M:%S"),
        "co2": sample.co2_ppm,
        "temp": sample.temp_c,
        "rh": sample.rh_pct,
        "seq": sample.seq,
    }


def status_payload(snapshot) -> dict:
    return {
        "state": snapshot.state.value,
        "label": snapshot.label,
        "detail": snapshot.detail,
    }


def load_samples(path: Path) -> list[Sample]:
    samples: list[Sample] = []
    text = path.read_bytes().decode("utf-8", errors="replace")
    for line_no, line in enumerate(text.split("\n"), start=1):
        parsed = parse_line(line, line_no)
        if parsed.sample is not None:
            samples.append(parsed.sample)
    return samples


def is_simulated(path: Path) -> bool:
    """三条判定，任一命中即视为非实测（docs/decisions.md D4）。"""
    parts = {part.lower() for part in path.parts}
    if "tests" in parts and "fixtures" in parts:
        return True
    if path.name.upper().startswith("SIM_"):
        return True
    head = path.read_text(encoding="utf-8", errors="replace")[:2000]
    if "# fw=" not in head:
        return True
    return "fw=sim" in head


class DataHub:
    """一份数据，两个消费者：浏览器（SSE）和桌面浮层（监听器）。"""

    def __init__(self, source: dict, *, capacity: int = 1440) -> None:
        self.source = source
        self.store = SampleStore(capacity)
        self.status = StatusMachine()
        self.status.attach(time.monotonic())
        self.bad_rows = 0
        self.received = 0

        self._lock = threading.Lock()
        self._subscribers: set[queue.Queue] = set()
        self._listeners: list = []

    # ------------------------------------------------------------ 订阅

    def subscribe(self) -> queue.Queue:
        channel: queue.Queue = queue.Queue(maxsize=200)
        with self._lock:
            self._subscribers.add(channel)
        return channel

    def unsubscribe(self, channel: queue.Queue) -> None:
        with self._lock:
            self._subscribers.discard(channel)

    def add_listener(self, callback) -> None:
        with self._lock:
            self._listeners.append(callback)

    # ------------------------------------------------------------ 写入

    def add_sample(self, sample: Sample) -> None:
        with self._lock:
            self.store.add(sample)
            self.received += 1
        self.status.on_sample(time.monotonic())
        self._emit({"type": "sample", "sample": sample_payload(sample), "stats": self.stats()})

    def add_bad_row(self) -> None:
        with self._lock:
            self.bad_rows += 1
        self._emit({"type": "stats", "stats": self.stats()})

    def on_online(self) -> None:
        self.status.attach(time.monotonic())
        self.broadcast_status()

    def on_offline(self, reason: str = "") -> None:
        self.status.detach(time.monotonic())
        self.last_error = reason
        self.broadcast_status()

    def ingest_line(self, line: str) -> None:
        """串口每来一行就交给这里：数据、调试、错误、坏行各走各的。"""
        parsed = parse_line(line)
        now = time.monotonic()

        if parsed.kind == "comment":
            code = error_code(line)
            if code:
                self.status.on_device_error(code, now)
                self.broadcast_status()
            return
        if parsed.kind == "blank":
            return
        if parsed.sample is None:
            self.add_bad_row()
            self.status.on_bad_line(now)
            self._emit({"type": "status", "status": status_payload(self.status.snapshot(now))})
            return
        self.add_sample(parsed.sample)

    def broadcast_status(self) -> None:
        self._emit({"type": "status", "status": status_payload(self.status.snapshot(time.monotonic()))})

    def stats(self) -> dict:
        return {"today_count": self.received, "bad_rows": self.bad_rows}

    # ------------------------------------------------------------ 快照

    def snapshot(self) -> dict:
        with self._lock:
            samples = [sample_payload(item) for item in self.store]
            stats = {"today_count": self.received, "bad_rows": self.bad_rows}
        return {
            "source": self.source,
            "samples": samples,
            "status": status_payload(self.status.snapshot(time.monotonic())),
            "stats": stats,
        }

    def _emit(self, event: dict) -> None:
        with self._lock:
            channels = list(self._subscribers)
            listeners = list(self._listeners)
        for channel in channels:
            try:
                channel.put_nowait(event)
            except queue.Full:
                try:
                    channel.get_nowait()
                except queue.Empty:
                    pass
                try:
                    channel.put_nowait(event)
                except queue.Full:
                    pass
        for callback in listeners:
            try:
                callback(event)
            except Exception:  # noqa: BLE001 - 监听器异常不能影响数据链
                continue


class HubHandler(BaseHTTPRequestHandler):
    server_version = "VentHub/1.0"

    def log_message(self, *args) -> None:  # 静默，避免刷终端
        return

    @property
    def hub(self) -> DataHub:
        return self.server.hub  # type: ignore[attr-defined]

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._serve_file("main.html")
        elif path == "/api/state":
            self._serve_json(self.hub.snapshot())
        elif path == "/events":
            self._serve_events()
        else:
            self._serve_file(path.lstrip("/"))

    # ------------------------------------------------------------ 静态

    def _serve_file(self, relative: str) -> None:
        root = WEB_ROOT.resolve()
        try:
            target = (root / relative).resolve()
            target.relative_to(root)
        except (ValueError, OSError):
            return self._not_found()

        if not target.is_file():
            return self._not_found()

        content_type = CONTENT_TYPES.get(
            target.suffix.lower(), mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        )
        body = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _serve_json(self, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _not_found(self) -> None:
        body = b"not found"
        self.send_response(404)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ------------------------------------------------------------ SSE

    def _send_event(self, event: str, payload: dict | str) -> None:
        data = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
        message = f"event: {event}\ndata: {data}\n\n".encode("utf-8")
        self.wfile.write(message)
        self.wfile.flush()

    def _serve_events(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()

        channel = self.hub.subscribe()
        try:
            self.wfile.write(b"retry: 2000\n\n")
            self.wfile.flush()
            self._send_event("status", {"status": status_payload(self.hub.status.snapshot(time.monotonic()))})

            while True:
                try:
                    event = channel.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                self._send_event(event["type"], event)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            self.hub.unsubscribe(channel)


class HubHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    hub: DataHub


def start_server(hub: DataHub, port: int = 0, host: str = "127.0.0.1") -> tuple[HubHTTPServer, threading.Thread, int]:
    httpd = HubHTTPServer((host, port), HubHandler)
    httpd.hub = hub
    thread = threading.Thread(target=httpd.serve_forever, name="vent-http", daemon=True)
    thread.start()
    return httpd, thread, int(httpd.server_address[1])


class ReplayFeeder(threading.Thread):
    """按墙钟间隔推进样例；时间戳保持文件里的值，不改成当前时间。

    ``loop=True`` 时，一轮放完后把整段样本的时间戳整体前移（跨度 + 1 分钟），
    这样曲线会继续往右走，适合演示/长时间挂机；数据仍标记为非实测。
    """

    def __init__(
        self,
        samples: Iterable[Sample],
        hub: DataHub,
        interval: float = 0.12,
        *,
        loop: bool = False,
    ) -> None:
        super().__init__(name="vent-replay", daemon=True)
        self.samples = list(samples)
        self.hub = hub
        self.interval = max(0.0, interval)
        self.loop = loop
        self.stopped = threading.Event()

    def run(self) -> None:
        while not self.stopped.is_set():
            for sample in self.samples:
                if self.stopped.is_set():
                    return
                self.hub.add_sample(sample)
                if self.interval:
                    time.sleep(self.interval)
            if not self.loop or not self.samples:
                return
            # 每轮只把当前样本整体后移一个"跨度"，不能累加，否则时间戳会越跳越远
            delta = (self.samples[-1].ts - self.samples[0].ts).total_seconds() + 60.0
            self.samples = [
                Sample(
                    ts=item.ts + timedelta(seconds=delta),
                    seq=item.seq,
                    co2_ppm=item.co2_ppm,
                    temp_c=item.temp_c,
                    rh_pct=item.rh_pct,
                )
                for item in self.samples
            ]


class StatusTicker(threading.Thread):
    def __init__(self, hub: DataHub, interval: float = 0.5) -> None:
        super().__init__(name="vent-status", daemon=True)
        self.hub = hub
        self.interval = interval
        self.stopped = threading.Event()

    def run(self) -> None:
        while not self.stopped.wait(self.interval):
            self.hub.broadcast_status()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="教室通风 · 本地 Web 显示")
    parser.add_argument(
        "--replay",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "good_2h.csv",
        help="回放的 CSV",
    )
    parser.add_argument("--port", type=int, default=8765, help="网页监听端口，默认 8765；0=随机")
    parser.add_argument("--serial", dest="serial_port", help="串口设备，如 COM5；给了就走串口，不回放")
    parser.add_argument("--baud", type=int, default=115200, help="串口波特率，默认 115200")
    parser.add_argument("--aux-port", help="为读写模块预留的串口（本轮只登记、不打开）")
    parser.add_argument("--interval", type=float, default=0.12, help="回放推进间隔秒，默认 0.12")
    parser.add_argument("--preload", type=int, default=60, help="先灌多少条历史，默认 60")
    parser.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    parser.add_argument("--simulated", action="store_true", help="强制标记为非实测（样例演示用）")
    parser.add_argument("--loop", action="store_true", help="放完后整体后移时间戳继续放，适合演示")
    args = parser.parse_args(argv)

    if args.serial_port:
        source = {
            "kind": "serial",
            "name": args.serial_port,
            "simulated": False,
            "aux_port": args.aux_port or "",
        }
        samples: list[Sample] = []
    else:
        if not args.replay.is_file():
            print(f"找不到回放文件：{args.replay}", file=sys.stderr)
            return 2
        samples = load_samples(args.replay)
        if not samples:
            print("回放文件里没有可解析的数据行", file=sys.stderr)
            return 2
        source = {
            "kind": "replay",
            "name": args.replay.name,
            "simulated": args.simulated or is_simulated(args.replay),
            "aux_port": args.aux_port or "",
        }

    hub = DataHub(source)

    if not args.serial_port:
        preload = max(0, min(args.preload, len(samples)))
        for sample in samples[:preload]:
            hub.add_sample(sample)

    try:
        httpd, _, port = start_server(hub, args.port)
    except OSError:
        httpd, _, port = start_server(hub, 0)
    StatusTicker(hub).start()

    if args.serial_port:
        SerialFeeder(args.serial_port, hub, baudrate=args.baud).start()
        print(f"串口：{args.serial_port}（{args.baud} 8N1，只读）")
    else:
        preload = max(0, min(args.preload, len(samples)))
        ReplayFeeder(samples[preload:], hub, args.interval, loop=args.loop).start()

    if args.aux_port:
        print(f"读写模块串口已预留：{args.aux_port}（未打开，等硬件协议）")

    url = f"http://127.0.0.1:{port}/"
    print(f"服务已启动：{url}（Ctrl+C 停止）")
    if args.open:
        webbrowser.open(url)

    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        httpd.shutdown()
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
