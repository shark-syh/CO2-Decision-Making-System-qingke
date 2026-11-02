#!/usr/bin/env python
"""生成 tests/fixtures 下的 12 个协议样例（确定性，可重复运行）。

用法：
    python tests/fixtures/build_fixtures.py

数据不是随机噪声：用单区质量平衡（V=179 m³，本底 420 ppm，人均 0.019 m³/h）
加一阶温度/湿度模型，按真实课表切换人数与开窗状态，所以曲线看着像一天教室。
它只用于开发和界面演示，文件名不带 SIM_ 前缀但也没有 ``# fw=`` 真机头行，
界面会按"来源不明"打水印——详见 docs/decisions.md D4。
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.sim import Room, schedule  # noqa: E402

DATE = datetime(2026, 11, 3)

BOOT = "# fw=v0.1,boot=2026-11-03 07:58:12,dev=ESP32-S3-N16R8"
BOOT2 = "# fw=v0.1,boot=2026-11-03 12:30:58,dev=ESP32-S3-N16R8"
SD_OK = "# SD OK, I2C: 0x44 0x68"
WARMUP = "# warmup"

def stamp(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def data_row(dt: datetime, room: Room, seq: int, *, empty_co2: bool = False) -> str:
    co2 = "" if empty_co2 else str(int(round(room.co2)))
    return f"{stamp(dt)},{co2},{room.temp:.1f},{room.rh:.1f},{seq}"


def write(name: str, lines: list[str], *, encoding: str = "utf-8", newline: str = "\n") -> None:
    text = newline.join(lines) + newline
    (HERE / name).write_bytes(text.encode(encoding))


def build_good_2h() -> None:
    """1 行头 + 3 条调试行 + 120 条数据，全部有读数，seq 1-120。"""
    room = Room(co2=560.0, temp=19.8, rh=45.0)
    start = DATE + timedelta(hours=8)
    lines = [BOOT, SD_OK, WARMUP, "# room=高二(3)班,vol=179m3"]
    for i in range(120):
        dt = start + timedelta(minutes=i)
        people, window = schedule(dt.hour * 60 + dt.minute)
        room.step(people, window)
        lines.append(data_row(dt, room, i + 1))
    write("good_2h.csv", lines)


def build_good_24h() -> None:
    """1440 条，2 次重启头，3 处 CO₂ 空值，seq 连续。"""
    room = Room(co2=485.0, temp=18.6, rh=42.0)
    start = DATE
    empty_at = {623, 907, 1242}  # 10:23 / 15:07 / 20:42，模拟传感器超时
    lines: list[str] = [BOOT]
    seq = 0
    for minute in range(1440):
        dt = start + timedelta(minutes=minute)
        if minute == 751:  # 12:31 重启一次，验证多行头与 seq 续写
            lines.append(BOOT2)
            lines.append(SD_OK)
        people, window = schedule(minute)
        room.step(people, window)
        seq += 1
        lines.append(data_row(dt, room, seq, empty_co2=minute in empty_at))
    write("good_24h.csv", lines)


def build_bad() -> None:
    """10 个反例，每个只针对一条规则（允许 §6.2 列出的已知耦合）。"""

    # R5：CO₂ 写成 0
    write(
        "bad_co2_zero.csv",
        [
            "# expect=R5",
            "# note=CO2 读失败时被写成 0，会被当成真实读数",
            BOOT,
            "2026-11-03 08:15:00,612,21.4,48.2,1",
            "2026-11-03 08:16:00,0,21.4,48.1,2",
            "2026-11-03 08:17:00,655,21.3,48.0,3",
        ],
    )

    # R1：字段数不是 5
    write(
        "bad_field_count.csv",
        [
            "# expect=R1",
            "# note=少一段 / 多一段",
            BOOT,
            "2026-11-03 08:15:00,612,21.4,48.2,1",
            "2026-11-03 08:16:00,655,21.4,48.1",
            "2026-11-03 08:17:00,660,21.3,48.0,3,extra",
        ],
    )

    # R2：时间戳格式错
    write(
        "bad_ts_format.csv",
        [
            "# expect=R2",
            "# note=斜杠日期，且 25 点不合法",
            BOOT,
            "2026/11/03 08:15:00,612,21.4,48.2,1",
            "2026-11-03 25:16:00,655,21.4,48.1,2",
            "2026-11-03 08:17:00,660,21.3,48.0,3",
        ],
    )

    # R3：文件名日期是 11-03，行内是 11-02
    write(
        "20261103_bad_ts_date.csv",
        [
            "# expect=R3",
            "# note=RTC 日期错位，数据会写进错误的文件",
            BOOT,
            "2026-11-02 23:58:00,612,21.4,48.2,1",
            "2026-11-02 23:59:00,655,21.4,48.1,2",
            "2026-11-02 23:59:30,660,21.3,48.0,3",
        ],
    )

    # R4：重复时间戳
    write(
        "bad_duplicate_ts.csv",
        [
            "# expect=R4",
            "# note=同一秒写了两条",
            BOOT,
            "2026-11-03 08:15:00,612,21.4,48.2,1",
            "2026-11-03 08:15:00,655,21.4,48.1,2",
            "2026-11-03 08:17:00,660,21.3,48.0,3",
        ],
    )

    # R8：seq 跳号
    write(
        "bad_seq_jump.csv",
        [
            "# expect=R8",
            "# note=第 3 条丢了，seq 从 2 跳到 4",
            BOOT,
            "2026-11-03 08:15:00,612,21.4,48.2,1",
            "2026-11-03 08:16:00,655,21.4,48.1,2",
            "2026-11-03 08:17:00,660,21.3,48.0,4",
        ],
    )

    # R9：CRLF
    write(
        "bad_crlf.csv",
        [
            "# expect=R9",
            "# note=Windows 记事本改过，行尾变成 CRLF",
            BOOT,
            "2026-11-03 08:15:00,612,21.4,48.2,1",
            "2026-11-03 08:16:00,655,21.4,48.1,2",
        ],
        newline="\r\n",
    )

    # R10：BOM
    (HERE / "bad_bom.csv").write_bytes(
        b"\xef\xbb\xbf"
        + "\n".join(
            [
                "# expect=R10",
                "# note=文件开头带 UTF-8 BOM，会顶在 # 前面",
                BOOT,
                "2026-11-03 08:15:00,612,21.4,48.2,1",
                "2026-11-03 08:16:00,655,21.4,48.1,2",
            ]
        ).encode("utf-8")
        + b"\n"
    )

    # R10：中文（同时伴随 R8，见 protocol §6.2）
    write(
        "bad_chinese.csv",
        [
            "# expect=R10",
            "# note=seq 字段被写成了 '1 教室'",
            BOOT,
            "2026-11-03 08:15:00,612,21.4,48.2,1",
            "2026-11-03 08:16:00,655,21.4,48.1,1 教室",
        ],
    )

    # R11：断档 5 分钟（跨度 < 60 min，不触发 R12）
    write(
        "bad_interval.csv",
        [
            "# expect=R11",
            "# note=08:02 之后断了 5 分钟",
            BOOT,
            "2026-11-03 08:00:00,612,21.4,48.2,1",
            "2026-11-03 08:01:00,655,21.4,48.1,2",
            "2026-11-03 08:02:00,660,21.3,48.0,3",
            "2026-11-03 08:07:00,701,21.2,47.9,4",
            "2026-11-03 08:08:00,712,21.2,47.9,5",
        ],
    )


def main() -> None:
    build_good_2h()
    build_good_24h()
    build_bad()

    files = sorted(p.name for p in HERE.glob("*.csv"))
    print(f"生成 {len(files)} 个样例 -> {HERE}")
    for name in files:
        lines = (HERE / name).read_bytes().decode("utf-8-sig").splitlines()
        rows = [ln for ln in lines if ln and not ln.startswith("#")]
        print(f"  {name:<30} 数据行 {len(rows):>4}")


if __name__ == "__main__":
    main()
