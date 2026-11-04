"""暴露剂量：把"超标多久、超了多少"积成一个数。

研讨结论（《待决问题》A）说得很直接：45 人教室上课 7 分钟就破 1000 ppm，
任何开窗策略都无法让教室持续达标，所以主指标不能用"达标率/ROC"，要用剂量：

    D = Σ max(C − C_th, 0) · Δt        # 单位 ppm·h

实现上有三条硬约束：

1. **不插值**：只对两端都有读数的相邻样本积分；空值处断开，不补 0、不补线。
2. **跨断档不计**：相邻两点间隔超过 ``max_gap_s``（默认 3 分钟，即 3 个采样周期）
   视为断档，这段直接不计入，并记一次 ``gaps_skipped``。
3. **超标时长按线性插值算**：只影响"超标多少分钟"这个副指标，不影响剂量值。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from app.protocol import Sample


@dataclass(frozen=True)
class DoseResult:
    """一段序列的剂量统计。``ppm_h`` 是主指标，其余是体检数据。"""

    c_th: float
    ppm_h: float
    above_minutes: float
    included_hours: float
    span_hours: float
    coverage: float
    mean_ppm: float | None
    peak_ppm: float | None
    n_pairs: int
    gaps_skipped: int

    def as_dict(self) -> dict:
        return {
            "c_th": self.c_th,
            "ppm_h": self.ppm_h,
            "above_minutes": self.above_minutes,
            "included_hours": self.included_hours,
            "span_hours": self.span_hours,
            "coverage": self.coverage,
            "mean_ppm": self.mean_ppm,
            "peak_ppm": self.peak_ppm,
            "n_pairs": self.n_pairs,
            "gaps_skipped": self.gaps_skipped,
        }


def dose(samples: Sequence[Sample], *, c_th: float = 1000.0, max_gap_s: float = 180.0) -> DoseResult:
    """梯形积分算暴露剂量。样本顺序必须与时间顺序一致。"""
    if c_th < 0:
        raise ValueError("c_th 不能为负")

    total_ppm_s = 0.0
    above_s = 0.0
    included_s = 0.0
    weighted_ppm_s = 0.0
    n_pairs = 0
    gaps = 0
    peak: float | None = None

    valid = [sample for sample in samples if sample.co2_ppm is not None]
    for sample in valid:
        peak = sample.co2_ppm if peak is None else max(peak, sample.co2_ppm)

    previous: Sample | None = None
    for sample in samples:
        if sample.co2_ppm is not None:
            if previous is None or previous.co2_ppm is None:
                previous = sample
                continue
            dt = (sample.ts - previous.ts).total_seconds()
            if dt <= 0:
                previous = sample
                continue
            if dt > max_gap_s:
                gaps += 1
                previous = sample
                continue

            c1 = float(previous.co2_ppm)
            c2 = float(sample.co2_ppm)
            e1 = max(c1 - c_th, 0.0)
            e2 = max(c2 - c_th, 0.0)

            total_ppm_s += 0.5 * (e1 + e2) * dt
            weighted_ppm_s += 0.5 * (c1 + c2) * dt
            included_s += dt
            above_s += _above_seconds(c1, c2, c_th, dt)
            n_pairs += 1
        previous = sample

    span_hours = 0.0
    if len(samples) >= 2:
        span_hours = max((samples[-1].ts - samples[0].ts).total_seconds(), 0.0) / 3600.0
    included_hours = included_s / 3600.0
    return DoseResult(
        c_th=c_th,
        ppm_h=total_ppm_s / 3600.0,
        above_minutes=above_s / 60.0,
        included_hours=included_hours,
        span_hours=span_hours,
        coverage=(included_hours / span_hours) if span_hours > 0 else 0.0,
        mean_ppm=(weighted_ppm_s / included_s) if included_s > 0 else None,
        peak_ppm=peak,
        n_pairs=n_pairs,
        gaps_skipped=gaps,
    )


def _above_seconds(c1: float, c2: float, c_th: float, dt: float) -> float:
    """一段线性变化的浓度里，大于阈值的时长（秒）。"""
    if c1 >= c_th and c2 >= c_th:
        return dt
    if c1 < c_th and c2 < c_th:
        return 0.0
    if c2 > c1:  # 从线下升到线上：穿过阈值之后的那一段
        fraction = (c2 - c_th) / (c2 - c1)
    else:  # 从线上降到线下：穿过阈值之前的那一段
        fraction = (c1 - c_th) / (c1 - c2)
    return dt * max(0.0, min(1.0, fraction))
