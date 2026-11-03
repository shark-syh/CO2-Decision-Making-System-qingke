"""串口数据源：只读、断线自动重连。

硬件到货后：

    python -m app.server --port COM5
    python -m app.desktop --port COM5

``aux_port`` 是给"读写模块"预留的串口：本轮只登记、不打开，等硬件协议确定后再接。
软件对主串口只读，不发送任何字节。
"""

from __future__ import annotations

import threading
import time

from app.protocol import BAUDRATE, BYTESIZE, PARITY, STOPBITS


def list_ports() -> list[dict]:
    """给设置页的 COM 口下拉用；没有 pyserial 或枚举失败时返回空列表。"""
    try:
        from serial.tools.list_ports import comports
    except Exception:  # noqa: BLE001 - 没装驱动/没插硬件都不是致命错误
        return []
    try:
        return [
            {
                "device": port.device,
                "description": port.description or "",
                "hwid": port.hwid or "",
            }
            for port in comports()
        ]
    except Exception:  # noqa: BLE001
        return []


class SerialFeeder(threading.Thread):
    def __init__(
        self,
        port: str,
        hub,
        *,
        baudrate: int = BAUDRATE,
        reconnect: float = 2.0,
        idle_sleep: float = 0.05,
        opener=None,
    ) -> None:
        super().__init__(name="vent-serial", daemon=True)
        self.port = port
        self.hub = hub
        self.baudrate = baudrate
        self.reconnect = max(0.2, reconnect)
        self.idle_sleep = max(0.0, idle_sleep)
        self.opener = opener or self._open
        self.stopped = threading.Event()

    def _open(self):
        import serial

        return serial.Serial(
            self.port,
            baudrate=self.baudrate,
            bytesize=BYTESIZE,
            parity=PARITY,
            stopbits=STOPBITS,
            timeout=1,
        )

    def run(self) -> None:
        while not self.stopped.is_set():
            try:
                device = self.opener()
            except Exception as exc:  # noqa: BLE001 - 打不开就等下一次
                self.hub.on_offline(str(exc))
                if self.stopped.wait(self.reconnect):
                    return
                continue

            self.hub.on_online()
            try:
                while not self.stopped.is_set():
                    raw = device.readline()
                    if not raw:
                        if self.idle_sleep:
                            time.sleep(self.idle_sleep)
                        continue
                    line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                    self.hub.ingest_line(line)
            except Exception as exc:  # noqa: BLE001 - 拔线、驱动异常都走重连
                self.hub.on_offline(str(exc))
            finally:
                try:
                    device.close()
                except Exception:  # noqa: BLE001
                    pass

            if self.stopped.wait(self.reconnect):
                return
