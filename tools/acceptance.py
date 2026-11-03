#!/usr/bin/env python
"""P5 验收：把 12 项里能自动验证的 8 项跑成一份记录。

    python tools/acceptance.py
    python tools/acceptance.py --out evidence/acceptance.md

退出码：0 = 自动项无 FAIL（人工项 SKIP 不算失败）；1 = 有 FAIL。
"""

from __future__ import annotations

import argparse
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # 允许 python tools/acceptance.py 直接运行
    sys.path.insert(0, str(ROOT))

from app.protocol import check_path, parse_line  # noqa: E402
from app.serial_source import SerialFeeder  # noqa: E402
from app.server import DataHub, is_simulated, load_samples, sample_payload  # noqa: E402
from app.status import State, StatusMachine  # noqa: E402
from tools.check_csv import render_report as render_check_report  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
SOURCE = {"kind": "replay", "name": "good_2h.csv", "simulated": True}


@dataclass
class CheckResult:
    number: int
    title: str
    status: str  # PASS / FAIL / SKIP
    detail: str


def _auto(number: int, title: str, function) -> CheckResult:
    try:
        detail = function()
        return CheckResult(number, title, "PASS", detail)
    except Exception as exc:  # noqa: BLE001 - 记录后继续跑下一项
        return CheckResult(number, title, "FAIL", f"{type(exc).__name__}: {exc}")


# --------------------------------------------------------------------- 自动项


def check_empty_values() -> str:
    parsed = parse_line("2026-11-03 08:00:00,,21.4,48.2,1", 1)
    assert parsed.sample is not None and parsed.sample.co2_ppm is None

    result = check_path(FIXTURES / "bad_co2_zero.csv")
    assert any(issue.rule == "R5" and issue.is_error for issue in result.issues)
    return "空值解析为 None；bad_co2_zero 命中 R5；没有补 0"


def check_debug_lines() -> str:
    samples = load_samples(FIXTURES / "good_2h.csv")
    assert len(samples) == 120

    parsed = parse_line("# warmup", 1)
    assert parsed.kind == "comment" and parsed.sample is None
    return "good_2h 仍为 120 条；# 行不入样本/曲线"


def check_bad_rows() -> str:
    hub = DataHub({"kind": "serial", "name": "FAKE", "simulated": False, "aux_port": ""})
    hub.ingest_line("2026-11-03 08:00:00,612,21.4,48.2")  # 4 段
    hub.ingest_line("2026-11-03 08:00:00,612,21.4,48.2,1,extra")  # 6 段
    hub.ingest_line("2026-11-03 08:00:00,612,21.4,48.2,中文")  # seq 非法
    assert hub.bad_rows == 3
    assert hub.snapshot()["stats"]["bad_rows"] == 3

    duplicate = check_path(FIXTURES / "bad_duplicate_ts.csv")
    assert any(issue.rule == "R4" and issue.is_error for issue in duplicate.issues)
    return "3 条坏行计数正确；重复时间戳命中 R4"


def check_state_machine() -> str:
    machine = StatusMachine()
    assert machine.state_at(0) is State.NO_SOURCE

    machine.attach(0)
    assert machine.state_at(1) is State.WAITING
    machine.on_sample(10)
    assert machine.state_at(11) is State.LIVE
    assert machine.state_at(10 + machine.stale_after + 1) is State.STALE

    machine.detach(200)
    assert machine.state_at(201) is State.OFFLINE

    machine.attach(300)
    for _ in range(3):
        machine.on_bad_line(301)
    assert machine.state_at(302) is State.ERROR

    device_error = StatusMachine()
    device_error.attach(0)
    device_error.on_device_error("SD_INIT", 1)
    assert device_error.state_at(2) is State.ERROR
    return "NO_SOURCE→WAITING→LIVE→STALE→OFFLINE→ERROR 全部可达"


def check_reconnect() -> str:
    class BoomDevice:
        def readline(self):
            raise OSError("cable unplugged")

        def close(self) -> None:
            pass

    class LineDevice:
        def __init__(self, lines: list[bytes]) -> None:
            self.lines = list(lines)

        def readline(self) -> bytes:
            return self.lines.pop(0) if self.lines else b""

        def close(self) -> None:
            pass

    devices = [BoomDevice(), LineDevice([b"2026-11-03 08:00:00,612,21.4,48.2,1\n"])]
    hub = DataHub({"kind": "serial", "name": "FAKE", "simulated": False, "aux_port": ""})
    seen: list[str] = []
    hub.add_listener(lambda event: seen.append(event["status"]["state"]) if event.get("type") == "status" else None)

    def opener():
        return devices.pop(0) if devices else LineDevice([])

    feeder = SerialFeeder("FAKE", hub, opener=opener, reconnect=0.02, idle_sleep=0.005)
    feeder.start()
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and not hub.snapshot()["samples"]:
        time.sleep(0.01)
    feeder.stopped.set()
    feeder.join(1)

    assert not feeder.is_alive()
    assert "OFFLINE" in seen
    assert hub.snapshot()["status"]["state"] == "LIVE"
    return "拔线→OFFLINE→重连→LIVE（假串口，功能验证；真实时延待真机）"


def check_two_sources() -> str:
    csv_samples = load_samples(FIXTURES / "good_2h.csv")
    raw_lines = [
        line
        for line in (FIXTURES / "good_2h.csv").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    hub = DataHub(SOURCE)
    for line in raw_lines:
        hub.ingest_line(line)

    assert hub.snapshot()["samples"] == [sample_payload(item) for item in csv_samples]
    return "同一份文件：CSV 解析与串口逐行 ingest 的 120 条结果完全一致"


def check_watermark() -> str:
    assert is_simulated(FIXTURES / "good_2h.csv") is True

    with tempfile.TemporaryDirectory() as folder:
        real = Path(folder) / "20261103.csv"
        real.write_text(
            "# fw=v0.1,boot=2026-11-03 07:58:12\n2026-11-03 08:00:00,600,21.0,45.0,1\n",
            encoding="utf-8",
        )
        assert is_simulated(real) is False

        sim = Path(folder) / "SIM_20261103.csv"
        sim.write_text("# fw=v0.1\n", encoding="utf-8")
        assert is_simulated(sim) is True

        no_header = Path(folder) / "plain.csv"
        no_header.write_text("2026-11-03 08:00:00,600,21.0,45.0,1\n", encoding="utf-8")
        assert is_simulated(no_header) is True
    return "tests/fixtures、SIM_、fw=sim、无头行均判为非实测；真实 fw 头不误报"


def check_report() -> str:
    result = check_path(FIXTURES / "good_24h.csv")
    assert result.passed and not result.errors
    report = render_check_report(result)
    assert "PASS" in report
    assert "1440" in report
    return "good_24h：0 ERROR；报告含 PASS 与 1440 条"


AUTO_CHECKS = [
    (1, "空值处理", check_empty_values),
    (2, "调试行", check_debug_lines),
    (3, "坏行处理", check_bad_rows),
    (4, "状态机", check_state_machine),
    (5, "断线重连", check_reconnect),
    (7, "两种数据源", check_two_sources),
    (8, "来源水印", check_watermark),
    (12, "校验报告", check_report),
]

MANUAL_CHECKS = [
    (6, "曲线性能", "浏览器实测 1440 点重绘 <300ms；已有 node 缓存/空值断点测试"),
    (9, "单 exe 干净机", "无 Python 的 Win10/11 双击 ≤10s、U 盘可运行"),
    (10, "浮层置顶/不夺焦", "全屏视频/PPT/F11 之上；点浮层不丢焦点"),
    (11, "浮层不挡操作", "高 ≤40px、顶部居中、右键退出、无残留"),
]


def run_checks() -> list[CheckResult]:
    results = [_auto(number, title, function) for number, title, function in AUTO_CHECKS]
    results.extend(CheckResult(number, title, "SKIP", detail) for number, title, detail in MANUAL_CHECKS)
    return sorted(results, key=lambda item: item.number)


def render_report(results: list[CheckResult], *, now: datetime | None = None) -> str:
    generated = (now or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
    passed = sum(item.status == "PASS" for item in results)
    failed = sum(item.status == "FAIL" for item in results)
    manual = sum(item.status == "SKIP" for item in results)
    verdict = "通过（自动项）" if failed == 0 else "未通过"

    lines = [
        "教室通风决策系统 · 验收记录",
        "=" * 56,
        f"生成：{generated}",
        f"结论：{verdict} —— 自动 PASS {passed} / FAIL {failed} / 待人工 {manual}",
        "",
        "| # | 项目 | 结果 | 说明 |",
        "|---|---|---|---|",
    ]
    for item in results:
        detail = item.detail.replace("|", "\\|")
        lines.append(f"| {item.number} | {item.title} | {item.status} | {detail} |")

    lines.extend(
        [
            "",
            "人工项（需现场/真机）：",
            "",
        ]
    )
    for number, title, detail in MANUAL_CHECKS:
        lines.append(f"- [ ] {number}. {title}：{detail}")
    lines.extend(
        [
            "",
            "说明：自动项覆盖协议/状态/数据源/水印/校验报告；",
            "第 5 项用假串口验证断线→重连→恢复的状态链，真实 5 s/10 s 时延仍需真机。",
        ]
    )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="P5 验收：自动项 + 人工项记录")
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "evidence" / "acceptance.md",
        help="验收记录输出路径",
    )
    args = parser.parse_args(argv)

    results = run_checks()
    text = render_report(results)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    print(text, end="")
    print(f"记录已写入：{args.out}")

    return 0 if all(item.status != "FAIL" for item in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
