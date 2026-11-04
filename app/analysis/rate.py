"""上升速率：滑动窗口最小二乘斜率（ppm/min）。

为什么用"最近 W 分钟斜率"而不是"两条相邻样本相减"：60 s 一条的 CO₂ 读数本身
有 ±20–30 ppm 的抖动，单步差分把这个抖动放大 60 倍成 1200–1800 ppm/h，
完全没法用。10 分钟窗口内有 10 个点，斜率的标准误大约降到 1/3。

退化情形的约定（写进 docs/analysis.md，报告里也要写）：

- 窗口内有效点 < ``min_points``（默认 5）→ 返回 ``None``，界面显示"数据不足"。
- 窗口内浓度没有上升 → 斜率照样返回（可能是负数），是否当风险由
  :mod:`app.analysis.predict` 判断，本模块不替它决定。
- 窗口里混着开窗段 → 斜率会被拉平甚至变成负的，这是物理事实，不做修补。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Sequence

from app.analysis.base import Fit, co2_points, ols, window
from app.protocol import Sample


@dataclass(frozen=True)
class Slope:
    """一段窗口的斜率结果。``r2`` 低说明窗口内不接近线性（例如中途开窗）。"""

    ppm_per_min: float
    r2: float
    n: int
    window_min: float
    start: datetime
    end: datetime

    @property
    def ppm_per_hour(self) -> float:
        return self.ppm_per_min * 60.0

    @property
    def low_confidence(self) -> bool:
        return self.r2 < 0.5


def fit_slope(
    samples: Sequence[Sample],
    *,
    window_min: float = 10.0,
    end: datetime | None = None,
    min_points: int = 5,
) -> Slope | None:
    """以 ``end`` 为终点、回看 ``window_min`` 分钟，拟合 CO₂ 斜率。"""
    if window_min <= 0:
        raise ValueError("window_min 必须为正")
    if min_points < 2:
        raise ValueError("min_points 至少为 2")

    chunk = window(samples, end, window_min)
    points = co2_points(chunk)
    if len(points) < min_points:
        return None

    fit: Fit | None = ols([point[0] for point in points], [point[1] for point in points])
    if fit is None:
        return None

    return Slope(
        ppm_per_min=fit.slope,
        r2=fit.r2,
        n=fit.n,
        window_min=window_min,
        start=chunk[0].ts if chunk else samples[0].ts,
        end=chunk[-1].ts if chunk else samples[-1].ts,
    )
