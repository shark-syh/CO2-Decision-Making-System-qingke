"""样本缓冲与本地镜像日志。

- :class:`SampleStore` 是界面唯一的数据来源：容量固定（默认 24 h = 1440 点），
  超出丢最旧的，不会无限吃内存。
- :class:`MirrorLog` 把串口收到的原始行按天追加到 ``logs/``，每条 close，
  掉电最多丢一行。它和设备自己写的 ``/DATA`` 是两份独立数据，互不干扰。
"""

from __future__ import annotations

from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Iterable, Iterator

from app.protocol import Sample

DEFAULT_CAPACITY = 1440

FIELDS = ("co2_ppm", "temp_c", "rh_pct")


class SampleStore:
    def __init__(self, capacity: int = DEFAULT_CAPACITY) -> None:
        if capacity < 1:
            raise ValueError("capacity 至少为 1")
        self._capacity = capacity
        self._samples: deque[Sample] = deque(maxlen=capacity)

    def add(self, sample: Sample) -> None:
        self._samples.append(sample)

    def extend(self, samples: Iterable[Sample]) -> None:
        for sample in samples:
            self.add(sample)

    def clear(self) -> None:
        self._samples.clear()

    @property
    def capacity(self) -> int:
        return self._capacity

    @property
    def latest(self) -> Sample | None:
        return self._samples[-1] if self._samples else None

    def all(self) -> list[Sample]:
        return list(self._samples)

    def since(self, ts: datetime) -> list[Sample]:
        return [sample for sample in self._samples if sample.ts >= ts]

    def series(self, field: str) -> tuple[list[datetime], list[float | None]]:
        """取一条曲线的 (时间, 值)；空值是 ``None``，由界面决定断线还是留白。"""
        if field not in FIELDS:
            raise ValueError(f"field 必须是 {FIELDS} 之一，收到 {field!r}")
        times: list[datetime] = []
        values: list[float | None] = []
        for sample in self._samples:
            times.append(sample.ts)
            value = getattr(sample, field)
            values.append(None if value is None else float(value))
        return times, values

    def __len__(self) -> int:
        return len(self._samples)

    def __iter__(self) -> Iterator[Sample]:
        return iter(self._samples)

    def __bool__(self) -> bool:
        return bool(self._samples)


class MirrorLog:
    """``logs/YYYYMMDD.csv``，首行 ``# app=...,src=...,port=...``。

    只在界面线程调用；每条 open→append→close，和装置的写盘策略一致。
    """

    def __init__(
        self,
        directory: str | Path,
        *,
        app_version: str = "0.8.0",
        src: str = "serial",
        port: str = "",
    ) -> None:
        self.directory = Path(directory)
        header = f"# app=v{app_version},src={src}"
        if port:
            header += f",port={port}"
        self.header = header
        self.last_path: Path | None = None

    def write(self, raw: str, now: datetime | None = None) -> Path | None:
        """追加一行原始文本；空行直接忽略，返回写入的文件路径。"""
        line = raw.rstrip("\r\n")
        if not line.strip():
            return None

        day = (now or datetime.now()).strftime("%Y%m%d")
        path = self.directory / f"{day}.csv"
        self.directory.mkdir(parents=True, exist_ok=True)

        is_new = not path.exists()
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            if is_new:
                handle.write(self.header + "\n")
            handle.write(line + "\n")

        self.last_path = path
        return path
