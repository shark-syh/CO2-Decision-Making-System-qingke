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
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterable

from app import __version__
from app.browser import open_url
from app.config import DEFAULTS, load_settings, logs_dir, save_settings, validate_settings
from app.protocol import Sample, error_code, parse_line
from app.serial_source import SerialFeeder, list_ports
from app.status import StatusMachine
from app.store import MirrorLog, SampleStore

WEB_ROOT = Path(__file__).resolve().parent / "web"


def default_replay() -> Path:
    """打包后从 bundle 里的 demo 目录取，开发态用测试样例。"""
    if getattr(sys, "frozen", False):
        bundle = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
        return bundle / "demo" / "SIM_good_2h.csv"
    return Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "good_2h.csv"


DEFAULT_REPLAY = default_replay()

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


def load_mirror_samples(directory: str | Path, limit: int = 1440) -> list[Sample]:
    """重启时从最近一天的镜像日志回填，曲线接上上一段运行。"""
    folder = Path(directory)
    files = sorted(folder.glob("*.csv"))
    if not files:
        return []
    try:
        samples = load_samples(files[-1])
    except OSError:
        return []
    if limit <= 0:
        return []
    return samples[-limit:]


class DataHub:
    """一份数据，两个消费者：浏览器（SSE）和桌面浮层（监听器）。"""

    def __init__(
        self,
        source: dict,
        *,
        capacity: int = 1440,
        settings: dict | None = None,
        runtime: dict | None = None,
        mirror: MirrorLog | None = None,
    ) -> None:
        self.source = source
        self.store = SampleStore(capacity)
        self.status = StatusMachine()
        self.status.attach(time.monotonic())
        self.bad_rows = 0
        self.received = 0
        self.settings = {**DEFAULTS, **(settings or {})}
        self.runtime = dict(runtime or {})
        self.mirror = mirror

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

    def subscriber_count(self) -> int:
        """当前打开的页面数（SSE 连接）；浮层据此判断网页是否还开着。"""
        with self._lock:
            return len(self._subscribers)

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

    def preload(self, samples: Iterable[Sample]) -> int:
        """把镜像日志里的历史灌进缓冲；不改状态机的“已连接”，只让曲线接上。

        历史最新一条如果已经过了 90 s，状态会自然落到 STALE，而不是 LIVE。
        """
        items = list(samples)
        if not items:
            return 0
        now = time.monotonic()
        with self._lock:
            for item in items:
                self.store.add(item)
            self.received += len(items)
        age = max(0.0, (datetime.now() - items[-1].ts).total_seconds())
        self.status.on_sample(now - min(age, 86400.0))
        return len(items)

    def on_online(self) -> None:
        self.status.attach(time.monotonic())
        self.broadcast_status()

    def on_offline(self, reason: str = "") -> None:
        self.status.detach(time.monotonic())
        self.last_error = reason
        self.broadcast_status()

    def ingest_line(self, line: str) -> None:
        """串口每来一行就交给这里：镜像、数据、调试、错误、坏行各走各的。"""
        if self.mirror is not None:
            try:
                self.mirror.write(line)
            except OSError:
                # 日志盘写不进去不能拖垮数据链；界面上仍继续显示实时值
                pass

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

    def update_settings(self, settings: dict) -> dict:
        """阈值等显示参数可以热更新：写进 hub 并广播给所有页面。"""
        with self._lock:
            self.settings = {**DEFAULTS, **settings}
            snapshot = dict(self.settings)
        self._emit({"type": "settings", "settings": snapshot})
        return snapshot

    # ------------------------------------------------------------ 快照

    def snapshot(self) -> dict:
        with self._lock:
            samples = [sample_payload(item) for item in self.store]
            stats = {"today_count": self.received, "bad_rows": self.bad_rows}
            settings = dict(self.settings)
            runtime = dict(self.runtime)
        return {
            "source": self.source,
            "samples": samples,
            "status": status_payload(self.status.snapshot(time.monotonic())),
            "stats": stats,
            "settings": settings,
            "runtime": runtime,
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
        elif path == "/api/ports":
            self._serve_json({"ports": list_ports()})
        elif path == "/events":
            self._serve_events()
        else:
            self._serve_file(path.lstrip("/"))

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
        path = self.path.split("?", 1)[0]
        if path == "/api/settings":
            self._handle_settings()
        else:
            self._not_found()

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        if length <= 0 or length > 65536:
            return None
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None

    def _handle_settings(self) -> None:
        payload = self._read_json()
        if not isinstance(payload, dict):
            self._serve_json({"error": "请求体必须是 JSON 对象"}, status=400)
            return
        try:
            cleaned = validate_settings(payload, base=load_settings())
        except ValueError as exc:
            self._serve_json({"error": str(exc)}, status=400)
            return
        try:
            save_settings(cleaned)
        except OSError as exc:
            self._serve_json({"error": f"写入 config.ini 失败：{exc}"}, status=500)
            return
        self.hub.update_settings(cleaned)
        self._serve_json({"settings": cleaned, "saved": True})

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

    def _serve_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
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
                    event = channel.get(timeout=1)
                except queue.Empty:
                    # 1 s 一次的 ping：网页关掉后能尽快发现，浮层才能跟着退出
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
    settings = load_settings()
    parser = argparse.ArgumentParser(description="教室通风 · 本地 Web 显示")
    parser.add_argument(
        "--replay",
        type=Path,
        default=None,
        help="回放的 CSV；默认读 config.ini，没有就用自带样例",
    )
    parser.add_argument("--port", type=int, default=8765, help="网页监听端口，默认 8765；0=随机")
    parser.add_argument("--serial", dest="serial_port", default=None, help="串口设备，如 COM5；给了就走串口，不回放")
    parser.add_argument("--baud", type=int, default=None, help="串口波特率，默认读配置（115200）")
    parser.add_argument("--aux-port", default=None, help="为读写模块预留的串口（本轮只登记、不打开）")
    parser.add_argument("--interval", type=float, default=0.12, help="回放推进间隔秒，默认 0.12")
    parser.add_argument("--preload", type=int, default=60, help="先灌多少条历史，默认 60")
    parser.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    parser.add_argument("--simulated", action="store_true", help="强制标记为非实测（样例演示用）")
    parser.add_argument("--loop", action="store_true", help="放完后整体后移时间戳继续放，适合演示")
    args = parser.parse_args(argv)

    # 优先级：命令行 > config.ini > 内置默认
    if args.serial_port is not None:
        serial_port = args.serial_port
    elif args.replay is not None:
        serial_port = None
    else:
        serial_port = settings["serial_port"] or None

    baud = args.baud if args.baud is not None else int(settings["baud"])
    aux_port = args.aux_port if args.aux_port is not None else str(settings["aux_port"] or "")
    replay_path = args.replay or (Path(settings["replay"]) if settings["replay"] else DEFAULT_REPLAY)

    if serial_port:
        source = {
            "kind": "serial",
            "name": serial_port,
            "simulated": False,
            "aux_port": aux_port,
        }
        samples: list[Sample] = []
    else:
        if not replay_path.is_file():
            print(f"找不到回放文件：{replay_path}", file=sys.stderr)
            return 2
        samples = load_samples(replay_path)
        if not samples:
            print("回放文件里没有可解析的数据行", file=sys.stderr)
            return 2
        source = {
            "kind": "replay",
            "name": replay_path.name,
            "simulated": args.simulated or is_simulated(replay_path),
            "aux_port": aux_port,
        }

    runtime = {
        "kind": "serial" if serial_port else "replay",
        "serial_port": serial_port or "",
        # 内置样例不暴露 _MEIPASS 临时路径；空值表示“用自带样例”
        "replay": "" if serial_port or replay_path == DEFAULT_REPLAY else str(replay_path),
        "baud": baud,
        "aux_port": aux_port,
    }
    mirror = (
        MirrorLog(logs_dir(), app_version=__version__, src="serial", port=serial_port)
        if serial_port
        else None
    )
    hub = DataHub(source, settings=settings, runtime=runtime, mirror=mirror)

    if serial_port:
        restored = hub.preload(load_mirror_samples(logs_dir()))
        if restored:
            print(f"镜像回填：{restored} 条（{logs_dir()}）")

    if not serial_port:
        preload = max(0, min(args.preload, len(samples)))
        for sample in samples[:preload]:
            hub.add_sample(sample)

    try:
        httpd, _, port = start_server(hub, args.port)
    except OSError:
        httpd, _, port = start_server(hub, 0)
    StatusTicker(hub).start()

    if serial_port:
        SerialFeeder(serial_port, hub, baudrate=baud).start()
        print(f"串口：{serial_port}（{baud} 8N1，只读）")
    else:
        preload = max(0, min(args.preload, len(samples)))
        ReplayFeeder(samples[preload:], hub, args.interval, loop=args.loop).start()

    if aux_port:
        print(f"读写模块串口已预留：{aux_port}（未打开，等硬件协议）")

    url = f"http://127.0.0.1:{port}/"
    print(f"服务已启动：{url}（Ctrl+C 停止）")
    if args.open:
        open_url(url)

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
