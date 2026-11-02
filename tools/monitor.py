#!/usr/bin/env python
"""串口监视器：打开端口，只读，逐行显示原始数据、解析结果与运行状态。

    python tools/monitor.py --list          # 看有哪些串口
    python tools/monitor.py COM5           # 现场
    python tools/monitor.py loop://        # 无硬件时用 pyserial 回环

**只读**：本工具从不向串口写任何字节。端口被 Arduino 串口监视器占用时会直接报错，
按提示关掉那个窗口即可。
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.protocol import (  # noqa: E402
    BAUDRATE,
    BYTESIZE,
    PARITY,
    STOPBITS,
    error_code,
    parse_line,
)
from app.status import StatusMachine  # noqa: E402


def list_ports() -> int:
    try:
        from serial.tools import list_ports as serial_ports
    except ImportError:
        print("缺少 pyserial：pip install -r requirements.txt", file=sys.stderr)
        return 2

    ports = serial_ports.comports()
    if not ports:
        print("没有发现串口。检查数据线是否支持传输、驱动是否装好。")
        return 0
    for port in ports:
        print(f"{port.device:<8} {port.description}")
    return 0


def open_port(name: str):
    import serial

    return serial.Serial(
        name,
        baudrate=BAUDRATE,
        bytesize=BYTESIZE,
        parity=PARITY,
        stopbits=STOPBITS,
        timeout=1,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="只读串口监视器")
    parser.add_argument("port", nargs="?", help="COM5 或 loop://")
    parser.add_argument("--list", action="store_true", help="列出本机串口后退出")
    args = parser.parse_args(argv)

    if args.list or not args.port:
        return list_ports()

    import serial

    try:
        port = open_port(args.port)
    except serial.SerialException as exc:
        print(f"打不开 {args.port}：{exc}", file=sys.stderr)
        print("常见原因：端口被别的串口工具占用 / 驱动没装 / 数据线只能充电。", file=sys.stderr)
        return 1

    machine = StatusMachine()
    machine.attach(time.monotonic())
    print(f"已打开 {args.port}（{BAUDRATE} 8N1，只读）。Ctrl+C 退出。")

    last_state = None
    try:
        while True:
            raw = port.readline()
            now = time.monotonic()
            stamp = datetime.now().strftime("%H:%M:%S")

            if raw:
                text = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                parsed = parse_line(text)

                if parsed.kind == "data":
                    if parsed.sample is not None:
                        machine.on_sample(now)
                        print(f"[{stamp}] {parsed.sample.formatted()}")
                    else:
                        machine.on_bad_line(now)
                        print(f"[{stamp}] BAD  {text}")
                    for issue in parsed.issues:
                        print(f"         {issue.level:<5} {issue.rule}  {issue.message}")
                elif parsed.kind == "comment":
                    code = error_code(text)
                    if code:
                        machine.on_device_error(code, now)
                    print(f"[{stamp}] {text}")
            else:
                time.sleep(0.05)

            state = machine.state_at(now)
            if state is not last_state:
                snapshot = machine.snapshot(now)
                print(f"· 状态：{snapshot.label}（{snapshot.detail}）")
                last_state = state
    except KeyboardInterrupt:
        print("\n已停止。")
    except serial.SerialException as exc:
        machine.detach(time.monotonic())
        print(f"\n串口断开：{exc}", file=sys.stderr)
        return 1
    finally:
        try:
            port.close()
        except Exception:  # noqa: BLE001 - 关闭失败不影响退出
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
