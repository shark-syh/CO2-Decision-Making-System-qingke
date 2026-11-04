"""桌面端入口：本地 Web 服务 + 置顶浮层 + 浏览器。

    python -m app.desktop --replay tests/fixtures/good_2h.csv
    python -m app.desktop --check D:\\DATA\\20261103.CSV --quiet

- 浏览器负责主界面（HTML/CSS/GSAP）；
- 浮层只显示 CO₂/温度/状态，不做动效；
- 两者共用同一个 ``DataHub``，串口/回放只换数据来源。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QMessageBox

from app import __version__
from app.browser import focus_window, open_url
from app.config import load_settings, logs_dir
from app.island import Island
from app.pagewatch import PageWatcher
from app.protocol import CheckResult, check_path as check_file
from app.serial_source import SerialFeeder
from app.server import (
    DEFAULT_REPLAY,
    DataHub,
    ReplayFeeder,
    StatusTicker,
    is_simulated,
    load_mirror_samples,
    load_samples,
    start_server,
)
from app.store import MirrorLog
from tools.check_csv import render_report, write_report

PAGE_TITLE = "教室通风"


def open_page_or_focus(hub, url: str, *, title: str = PAGE_TITLE, focus=focus_window, open_page=open_url) -> str:
    """浮层左键：页面已开就提到前台，没开才新开标签。

    只看 ``subscriber_count() > 0`` 就 return 的老写法，会让"页面开着时点浮层"
    永远没反应——而浮层能活着本身往往就说明页面开着，等于这个按钮一直失效。
    """
    if hub.subscriber_count() > 0 and focus(title):
        return "focused"
    open_page(url)
    return "opened"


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


def _ensure_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv[:1])
    return app


def _show_check_error(message: str) -> None:
    _ensure_app()
    QMessageBox.critical(None, "数据文件校验", message)


def _show_check_dialog(result: CheckResult, text: str, written: Path | None) -> None:
    _ensure_app()
    box = QMessageBox()
    box.setWindowTitle("数据文件校验")
    box.setIcon(QMessageBox.Information if result.passed else QMessageBox.Warning)
    box.setText("校验通过" if result.passed else "校验未通过")

    summary = [
        f"ERROR {len(result.errors)} · WARN {len(result.warnings)}",
        f"数据行 {result.data_lines} · 有效样本 {result.samples} · 坏行 {result.bad_lines}",
    ]
    if written:
        summary.append(f"报告：{written}")
    box.setInformativeText("\n".join(summary))
    box.setDetailedText(text)

    open_button = box.addButton("打开报告", QMessageBox.ActionRole)
    close_button = box.addButton("关闭", QMessageBox.RejectRole)
    box.setDefaultButton(close_button)
    box.exec()
    if box.clickedButton() is open_button and written:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(written)))


def _emit(text: str, *, err: bool = False) -> None:
    """windowed exe 里 stdout/stderr 可能是 None，别让 --quiet 崩掉。"""
    stream = sys.stderr if err else sys.stdout
    if stream is None:
        return
    try:
        stream.write(text)
        stream.flush()
    except (OSError, ValueError):
        pass


def run_check(path: Path, *, quiet: bool = False) -> int:
    """校验 CSV：写 ``check_report.txt``，quiet 时只打印、不弹窗。"""

    if not path.is_file():
        message = f"文件不存在：\n{path}"
        if quiet:
            _emit(message + "\n", err=True)
        else:
            _show_check_error(message)
        return 2

    try:
        result = check_file(path)
    except OSError as exc:
        message = f"读取失败：\n{exc}"
        if quiet:
            _emit(message + "\n", err=True)
        else:
            _show_check_error(message)
        return 2

    text = render_report(result)
    written = write_report(result, text)

    if quiet:
        _emit(text)
        if written:
            _emit(f"\n报告已写入：{written}\n")
        return 0 if result.passed else 1

    _show_check_dialog(result, text, written)
    return 0 if result.passed else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="教室通风 · 网页显示 + 桌面浮层")
    parser.add_argument(
        "--replay",
        type=Path,
        default=None,
        help="回放的 CSV；默认读 config.ini，没有就用自带样例",
    )
    parser.add_argument("--port", type=int, default=8765, help="本地端口，默认 8765；0=随机")
    parser.add_argument("--serial", dest="serial_port", default=None, help="串口设备，如 COM5；给了就走串口")
    parser.add_argument("--baud", type=int, default=None, help="串口波特率，默认读配置（115200）")
    parser.add_argument("--aux-port", default=None, help="为读写模块预留的串口（本轮只登记、不打开）")
    parser.add_argument("--interval", type=float, default=0.12, help="回放推进间隔秒")
    parser.add_argument("--preload", type=int, default=60, help="启动前灌入多少条历史")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    parser.add_argument("--simulated", action="store_true", help="强制标记为非实测（样例演示用）")
    parser.add_argument("--loop", action="store_true", help="回放放完后继续循环，适合演示")
    parser.add_argument("--screenshot", type=Path, help="截一张浮层图后退出（自检用）")
    parser.add_argument("csv", nargs="?", type=Path, help="把 CSV 拖到 exe 上可直接校验")
    parser.add_argument("--check", type=Path, help="校验 CSV 并写 check_report.txt 后退出")
    parser.add_argument("--quiet", action="store_true", help="配合 --check：不弹窗，只输出报告")
    args = parser.parse_args(argv)

    if args.check is not None or args.csv is not None:
        return run_check(args.check or args.csv, quiet=args.quiet)

    settings = load_settings()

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

    samples = []
    if serial_port:
        source = {
            "kind": "serial",
            "name": serial_port,
            "simulated": False,
            "aux_port": aux_port,
        }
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
    url = f"http://127.0.0.1:{port}/"

    app = QApplication(sys.argv[:1])
    bridge = Bridge(hub)
    island = Island()
    bridge.sample.connect(island.update_sample)
    bridge.status.connect(island.update_status)
    def open_dashboard() -> None:
        open_page_or_focus(hub, url)

    island.set_open_page_callback(open_dashboard)
    island.show()
    hub.broadcast_status()

    ticker = StatusTicker(hub)
    ticker.start()

    if serial_port:
        feeder = SerialFeeder(serial_port, hub, baudrate=baud)
        print(f"串口：{serial_port}（{baud} 8N1，只读）")
    else:
        feeder = ReplayFeeder(samples[preload:], hub, args.interval, loop=args.loop)
    feeder.start()

    if aux_port:
        print(f"读写模块串口已预留：{aux_port}（未打开，等硬件协议）")

    print(f"网页：{url}")
    print("浮层：点击打开网页，右键退出")
    if not args.no_browser:
        opened = open_url(url)
        if opened == "default":
            QMessageBox.warning(
                None,
                "请用 Edge 或 Chrome 打开",
                f"没有找到 Edge / Chrome，默认浏览器可能是 IE，页面会显示异常。\n\n"
                f"请复制下面的地址到 Edge 或 Chrome 打开：\n{url}",
            )

    page_timer = None
    if not args.no_browser and args.screenshot is None:
        watcher = PageWatcher(hub, app.quit)
        page_timer = QTimer()
        page_timer.setInterval(500)
        page_timer.timeout.connect(watcher.poll)
        page_timer.start()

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
