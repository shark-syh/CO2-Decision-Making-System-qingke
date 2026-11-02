#!/usr/bin/env python
"""模拟装置：按协议吐数据，没有硬件也能把界面跑起来。

两种用法::

    # 生成一整天的 CSV（文件名带 SIM_，界面会打"非实测"水印）
    python tools/sim_device.py --out SIM_20261103.csv --hours 24

    # 按秒"直播"，喂给串口界面/浮层做演示
    python tools/sim_device.py --stdout --interval 1 --seconds 300

注意：这是**假数据**。文件名必须以 ``SIM_`` 开头，头行里的 ``fw=sim-`` 也标明来源，
界面按 docs/decisions.md D4 显示"模拟数据 · 非实测"。任何情况下不得当实测数据提交。
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterator

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.sim import Room, minute_of_day, schedule  # noqa: E402

SIM_VERSION = "sim-0.1"


def _seed_room(moment: datetime) -> Room:
    """按开始时刻给一个合理的初值，避免从 00:00 起跑时曲线太假。"""
    if moment.hour < 7:
        return Room(co2=485.0, temp=18.6, rh=42.0)
    return Room(co2=620.0, temp=19.0, rh=45.0)


def build_lines(
    start: datetime,
    minutes: int,
    *,
    err: str | None = None,
    empty_every: int = 0,
) -> Iterator[str]:
    """产出 ``# fw=sim-...`` 头 + ``minutes`` 条数据，时间戳严格 60 s 步进。"""
    yield f"# fw={SIM_VERSION},boot={start:%Y-%m-%d %H:%M:%S},dev=SIMULATOR"
    yield "# SD OK, I2C: 0x44 0x68"
    yield "# 模拟数据，非实测"

    room = _seed_room(start)
    for index in range(minutes):
        ts = start + timedelta(minutes=index)
        people, window = schedule(minute_of_day(ts))
        room.step(people, window)

        if err and index == 5:
            yield f"# ERR code={err}"

        empty = bool(empty_every) and index > 0 and index % empty_every == 0
        co2 = "" if empty else str(int(round(room.co2)))
        yield f"{ts:%Y-%m-%d %H:%M:%S},{co2},{room.temp:.1f},{room.rh:.1f},{index + 1}"


def _parse_start(value: str | None) -> datetime:
    if not value:
        return datetime.now().replace(second=0, microsecond=0)
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    except ValueError as exc:
        raise SystemExit(f"--start 格式应为 'YYYY-MM-DD HH:MM:SS'：{value!r}") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="按协议生成模拟数据（非实测）")
    parser.add_argument("--out", type=Path, help="写入这个 CSV（默认 SIM_<日期>.csv）")
    parser.add_argument("--hours", type=float, default=24.0, help="生成多少小时，默认 24")
    parser.add_argument("--start", help="起始时间 'YYYY-MM-DD HH:MM:SS'，默认现在")
    parser.add_argument("--stdout", action="store_true", help="按 --interval 实时打印到 stdout")
    parser.add_argument("--interval", type=float, default=1.0, help="stdout 模式每行间隔秒数，默认 1")
    parser.add_argument("--seconds", type=float, default=120.0, help="stdout 模式运行多少秒，默认 120")
    parser.add_argument("--empty-every", type=int, default=0, help="每 N 条故意留空一次 CO₂，0=不留空")
    parser.add_argument("--err", help="第 6 条前插入 # ERR code=...（如 SD_INIT）")
    args = parser.parse_args(argv)

    start = _parse_start(args.start)
    minutes = max(1, int(args.hours * 60))

    if args.stdout:
        lines = build_lines(start, minutes, err=args.err, empty_every=args.empty_every)
        deadline = time.monotonic() + max(0.0, args.seconds)
        try:
            for line in lines:
                print(line, flush=True)
                if time.monotonic() + args.interval > deadline:
                    break
                time.sleep(max(0.0, args.interval))
        except KeyboardInterrupt:
            print("\n已停止。", file=sys.stderr)
        return 0

    out = args.out or Path(f"SIM_{start:%Y%m%d}.csv")
    if not out.name.upper().startswith("SIM_"):
        print(f"提示：{out.name} 不以 SIM_ 开头，界面可能不会标记为模拟数据。", file=sys.stderr)

    out.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(build_lines(start, minutes, err=args.err, empty_every=args.empty_every)) + "\n"
    try:
        out.write_text(text, encoding="utf-8", newline="\n")
    except OSError as exc:
        print(f"写入失败：{exc}", file=sys.stderr)
        return 2
    print(f"已写入 {out}（{minutes} 条，起始 {start:%Y-%m-%d %H:%M:%S}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
