"""桌面端入口：本地 Web 服务 + 置顶浮层 + 浏览器。

    python -m app.desktop --replay tests/fixtures/good_2h.csv

- 浏览器负责主界面（HTML/CSS/GSAP）；
- 浮层只显示 CO₂/温度/状态，不做动效；
- 两者共用同一个 ``DataHub``，串口/回放只换数据来源。
"""

from __future__ import annotations

import argparse
import sys
import webbrowser
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication

from app.island import Island
from app.serial_source import SerialFeeder
from app.server import (
    DataHub,
    ReplayFeeder,
    StatusTicker,
    is_simulated,
    load_samples,
    start_server,
)


class Bridge(QObject):
    """把后台线程的事件转成 Qt 信号，避免跨线程碰控件。"""

    sample = Signal(object)
    status = Signal(object)

    def __init__(self, hub: DataHub) -> None:
        super().__init__()
        hub.add_listener(self._dispatch)

    def _dispatch(self, event: dict) -> None:
        if event.get("type") == "sample":
            self.sample.emit(event["sample"])
        elif event.get("type") == "status":
            self.status.emit(event["status"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="教室通风 · 网页显示 + 桌面浮层")
    parser.add_argument(
        "--replay",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "good_2h.csv",
        help="回放的 CSV",
    )
    parser.add_argument("--port", type=int, default=8765, help="本地端口，默认 8765；0=随机")
    parser.add_argument("--serial", dest="serial_port", help="串口设备，如 COM5；给了就走串口")
    parser.add_argument("--baud", type=int, default=115200, help="串口波特率，默认 115200")
    parser.add_argument("--aux-port", help="为读写模块预留的串口（本轮只登记、不打开）")
    parser.add_argument("--interval", type=float, default=0.12, help="回放推进间隔秒")
    parser.add_argument("--preload", type=int, default=60, help="启动前灌入多少条历史")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    parser.add_argument("--simulated", action="store_true", help="强制标记为非实测（样例演示用）")
    parser.add_argument("--loop", action="store_true", help="回放放完后继续循环，适合演示")
    parser.add_argument("--screenshot", type=Path, help="截一张浮层图后退出（自检用）")
    args = parser.parse_args(argv)

    samples = []
    if args.serial_port:
        source = {
            "kind": "serial",
            "name": args.serial_port,
            "simulated": False,
            "aux_port": args.aux_port or "",
        }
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
    url = f"http://127.0.0.1:{port}/"

    app = QApplication(sys.argv[:1])
    bridge = Bridge(hub)
    island = Island()
    bridge.sample.connect(island.update_sample)
    bridge.status.connect(island.update_status)
    island.set_open_page_callback(lambda: webbrowser.open(url))
    island.show()
    hub.broadcast_status()

    ticker = StatusTicker(hub)
    ticker.start()

    if args.serial_port:
        feeder = SerialFeeder(args.serial_port, hub, baudrate=args.baud)
        print(f"串口：{args.serial_port}（{args.baud} 8N1，只读）")
    else:
        feeder = ReplayFeeder(samples[preload:], hub, args.interval, loop=args.loop)
    feeder.start()

    if args.aux_port:
        print(f"读写模块串口已预留：{args.aux_port}（未打开，等硬件协议）")

    print(f"网页：{url}")
    print("浮层：右键可退出")
    if not args.no_browser:
        webbrowser.open(url)

    if args.screenshot:
        def capture() -> None:
            args.screenshot.parent.mkdir(parents=True, exist_ok=True)
            island.grab().save(str(args.screenshot))
            print(f"浮层截图：{args.screenshot}")
            app.quit()

        QTimer.singleShot(1200, capture)

    try:
        return app.exec()
    finally:
        feeder.stopped.set()
        ticker.stopped.set()
        httpd.shutdown()
        httpd.server_close()


if __name__ == "__main__":
    raise SystemExit(main())
