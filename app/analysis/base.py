"""分析层公共件：最小二乘、时间换算、有效样本。

这里没有业务结论，只有三件小事：

- :func:`ols` —— 一维最小二乘，附带 ``R²``；样本不足或没有变化时返回 ``None``。
- :func:`window` —— 截取"以某一时刻为终点、往前 N 分钟"的样本窗口。
- :func:`co2_points` / :func:`temp_points` —— 把 :class:`~app.protocol.Sample`
  拆成 ``(分钟, 数值)``，空值直接丢掉（不插值、不补 0，见 D2）。

所有函数的输入顺序都必须与时间顺序一致；分析层默认调用方已经按 ``ts`` 排好。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterable, Sequence

from app.protocol import Sample


@dataclass(frozen=True)
class Fit:
    """一条最小二乘拟合结果。``r2`` 在完全无变化时按定义取 1.0 或 0.0。"""

    slope: float
    intercept: float
    r2: float
    n: int


def ols(xs: Sequence[float], ys: Sequence[float]) -> Fit | None:
    """``y = a + b·x`` 的最小二乘；点数 < 2 或 x 全等时返回 ``None``。"""
    n = min(len(xs), len(ys))
    if n < 2:
        return None

    mean_x = sum(xs[:n]) / n
    mean_y = sum(ys[:n]) / n
    sxx = sum((xs[i] - mean_x) ** 2 for i in range(n))
    if sxx <= 1e-12:
        return None
    sxy = sum((xs[i] - mean_x) * (ys[i] - mean_y) for i in range(n))
    slope = sxy / sxx
    intercept = mean_y - slope * mean_x

    ss_tot = sum((ys[i] - mean_y) ** 2 for i in range(n))
    ss_res = sum((ys[i] - (intercept + slope * xs[i])) ** 2 for i in range(n))
    if ss_tot <= 1e-12:
        r2 = 1.0 if ss_res <= 1e-12 else 0.0
    else:
        r2 = 1.0 - ss_res / ss_tot
    return Fit(slope=slope, intercept=intercept, r2=max(0.0, min(1.0, r2)), n=n)


def hours_between(start: datetime, end: datetime) -> float:
    return (end - start).total_seconds() / 3600.0


def minutes_between(start: datetime, end: datetime) -> float:
    return (end - start).total_seconds() / 60.0


def window(samples: Sequence[Sample], end: datetime | None, minutes: float) -> list[Sample]:
    """取 ``end`` 之前 ``minutes`` 分钟内的样本（含端点，保持原顺序）。"""
    if not samples:
        return []
    if end is None:
        end = samples[-1].ts
    start = end - timedelta(minutes=minutes)
    return [sample for sample in samples if start <= sample.ts <= end]


def co2_points(samples: Iterable[Sample], *, origin: datetime | None = None) -> list[tuple[float, float]]:
    """``(相对分钟, CO₂)``；``co2_ppm is None`` 的点直接跳过。"""
    rows: list[tuple[datetime, float]] = [
        (sample.ts, float(sample.co2_ppm))
        for sample in samples
        if sample.co2_ppm is not None
    ]
    if not rows:
        return []
    base = origin or rows[0][0]
    return [(minutes_between(base, ts), value) for ts, value in rows]


def temp_points(samples: Iterable[Sample], *, origin: datetime | None = None) -> list[tuple[float, float]]:
    """``(相对分钟, 温度)``；``temp_c is None`` 的点直接跳过。"""
    rows: list[tuple[datetime, float]] = [
        (sample.ts, float(sample.temp_c))
        for sample in samples
        if sample.temp_c is not None
    ]
    if not rows:
        return []
    base = origin or rows[0][0]
    return [(minutes_between(base, ts), value) for ts, value in rows]


def interpolate_at(points: Sequence[tuple[float, float]], x: float, *, tolerance: float) -> float | None:
    """在 ``points`` 上按线性插值取 ``x``；两侧最近点超过 ``tolerance`` 分钟就不猜。"""
    if not points:
        return None
    if x < points[0][0] - tolerance or x > points[-1][0] + tolerance:
        return None
    for index in range(len(points) - 1):
        left, right = points[index], points[index + 1]
        if left[0] <= x <= right[0]:
            span = right[0] - left[0]
            if span <= 0:
                return left[1]
            ratio = (x - left[0]) / span
            return left[1] + ratio * (right[1] - left[1])
    nearest = min(points, key=lambda point: abs(point[0] - x))
    return nearest[1] if abs(nearest[0] - x) <= tolerance else None
