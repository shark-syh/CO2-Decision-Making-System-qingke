"""TTC 预测与建议分级。

``TTC = (C_th − C_now) / rate``（分钟）。它的价值不在"算得准"，而在"比事后报警早"：
单阈值报警要等浓度已经破线，TTC 预测在斜率稳定时能提前一个窗口给出提醒。

退化情形全部显式返回 ``reason``，不静默给数（《交接》§8.3）：

| 情形 | reason | ttc_min | 界面动作 |
|---|---|---|---|
| 窗口内有效点不足 | ``insufficient_data`` | ``None`` | 显示"数据不足" |
| 浓度不升（斜率 ≤ 0） | ``not_rising`` | ``None`` | 显示"无需通风"，不显示倒计时 |
| 已经超过阈值 | ``already_exceeded`` | ``0.0`` | 转"立即通风" |
| 正常 | ``ok`` | 计算值 | 按值分级 |

斜率 ≤ 0 时选"``None`` + 无需通风"而不是"``+∞``"：``None`` 在 JSON 里是 ``null``，
前端不用处理无穷大，报告里也不会出现"TTC = Infinity 分钟"这种句子。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Sequence

from app.analysis.base import window
from app.analysis.rate import fit_slope
from app.protocol import Sample

REASON_OK = "ok"
REASON_INSUFFICIENT = "insufficient_data"
REASON_NOT_RISING = "not_rising"
REASON_EXCEEDED = "already_exceeded"


@dataclass(frozen=True)
class Prediction:
    """某一时刻的预测结果。字段都带单位，方便直接进报告。"""

    reason: str
    c_now: float | None
    c_th: float
    ttc_min: float | None
    rate_ppm_per_min: float | None
    r2: float | None
    n: int
    low_confidence: bool = False

    @property
    def action(self) -> str:
        if self.reason == REASON_INSUFFICIENT:
            return "数据不足"
        if self.reason == REASON_EXCEEDED:
            return "立即通风"
        if self.reason == REASON_NOT_RISING:
            return "无需通风"
        if self.ttc_min is None:
            return "数据不足"
        if self.ttc_min <= 5:
            return "立即通风"
        if self.ttc_min <= 15:
            return "准备通风"
        if self.ttc_min <= 30:
            return "留意观察"
        return "保持观察"

    def as_dict(self) -> dict:
        return {
            "reason": self.reason,
            "action": self.action,
            "c_now_ppm": self.c_now,
            "c_th_ppm": self.c_th,
            "ttc_min": self.ttc_min,
            "rate_ppm_per_min": self.rate_ppm_per_min,
            "r2": self.r2,
            "n": self.n,
            "low_confidence": self.low_confidence,
        }


def predict(
    samples: Sequence[Sample],
    *,
    c_th: float = 1000.0,
    window_min: float = 10.0,
    end: datetime | None = None,
    min_points: int = 5,
    min_r2: float = 0.5,
) -> Prediction:
    """按最近 ``window_min`` 分钟的斜率估 TTC。"""
    chunk = window(samples, end, window_min)
    valid = [sample for sample in chunk if sample.co2_ppm is not None]
    if not valid:
        return Prediction(REASON_INSUFFICIENT, None, c_th, None, None, None, 0)

    c_now = float(valid[-1].co2_ppm)
    slope = fit_slope(samples, window_min=window_min, end=valid[-1].ts, min_points=min_points)
    if slope is None:
        return Prediction(REASON_INSUFFICIENT, c_now, c_th, None, None, None, len(valid))

    if c_now >= c_th:
        return Prediction(REASON_EXCEEDED, c_now, c_th, 0.0, slope.ppm_per_min, slope.r2, slope.n,
                          low_confidence=slope.r2 < min_r2)
    if slope.ppm_per_min <= 0:
        return Prediction(REASON_NOT_RISING, c_now, c_th, None, slope.ppm_per_min, slope.r2, slope.n,
                          low_confidence=slope.r2 < min_r2)

    ttc = (c_th - c_now) / slope.ppm_per_min
    return Prediction(REASON_OK, c_now, c_th, ttc, slope.ppm_per_min, slope.r2, slope.n,
                      low_confidence=slope.r2 < min_r2)


@dataclass(frozen=True)
class Crossing:
    """一次"从线下穿到线上"的事件。"""

    ts: datetime
    index: int
    c_before: float | None
    c_after: float


def crossings(samples: Sequence[Sample], c_th: float) -> list[Crossing]:
    """找出所有"上一次读数低于阈值、本次达到阈值"的时刻。"""
    events: list[Crossing] = []
    previous: Sample | None = None
    for index, sample in enumerate(samples):
        if sample.co2_ppm is None:
            continue
        value = float(sample.co2_ppm)
        if value >= c_th and (previous is not None and previous.co2_ppm is not None
                              and float(previous.co2_ppm) < c_th):
            events.append(Crossing(sample.ts, index, float(previous.co2_ppm), value))
        previous = sample
    return events


@dataclass(frozen=True)
class EvalResult:
    """历史回放式评估：报警提前量与误差。"""

    c_th: float
    n_events: int
    n_used: int
    lead_time_min: float | None
    mae_min: float | None
    hit_rate: float | None
    lead_horizon_min: float
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "c_th_ppm": self.c_th,
            "n_events": self.n_events,
            "n_used": self.n_used,
            "lead_time_min": self.lead_time_min,
            "mae_min": self.mae_min,
            "hit_rate": self.hit_rate,
            "lead_horizon_min": self.lead_horizon_min,
            "notes": self.notes,
        }


def evaluate(
    samples: Sequence[Sample],
    *,
    c_th: float = 1000.0,
    window_min: float = 10.0,
    lead_horizon_min: float = 15.0,
    max_lookback_min: float = 60.0,
    min_points: int = 5,
) -> EvalResult:
    """逐分钟试算 TTC，量出"提前量"和"预测误差"。

    提前量取**连续报警的起点**：从穿越时刻往前扫，只要 TTC ≤ 阈值就算一直报着，
    直到第一次 TTC 超过阈值或变为无效，那一段的长度就是提前量。这样不会把一小时前
    的低速率误判（TTC 偶尔小于阈值）当成"提前一小时预警"。
    """
    events = crossings(samples, c_th)
    if not events:
        return EvalResult(c_th, 0, 0, None, None, None, lead_horizon_min,
                          notes=["数据里没有从线下穿越到线上的事件，无法评估"])

    leads: list[float] = []
    errors: list[float] = []
    misses = 0

    for event in events:
        # 只在本轮"从线下开始爬升"之后找报警点：上一次还高于阈值的那条样本之后。
        begin = _previous_above_index(samples, event.index, c_th)
        start = max(begin, event.index - int(max_lookback_min))

        run_start: tuple[int, Sample] | None = None
        for index in range(event.index - 1, start - 1, -1):
            sample = samples[index]
            if sample.co2_ppm is None:
                break
            prediction = predict(samples[: index + 1], c_th=c_th,
                                 window_min=window_min, min_points=min_points)
            if prediction.ttc_min is None or prediction.ttc_min > lead_horizon_min:
                break
            run_start = (index, sample)

        if run_start is None:
            misses += 1
            continue

        index, sample = run_start
        prediction = predict(samples[: index + 1], c_th=c_th,
                             window_min=window_min, min_points=min_points)
        assert prediction.ttc_min is not None
        predicted_cross = sample.ts + timedelta(minutes=prediction.ttc_min)
        leads.append((event.ts - sample.ts).total_seconds() / 60.0)
        errors.append(abs((predicted_cross - event.ts).total_seconds()) / 60.0)

    n_events = len(events)
    n_used = len(leads)
    return EvalResult(
        c_th=c_th,
        n_events=n_events,
        n_used=n_used,
        lead_time_min=_median(leads),
        mae_min=(sum(errors) / len(errors)) if errors else None,
        hit_rate=(n_used / n_events) if n_events else None,
        lead_horizon_min=lead_horizon_min,
        notes=([f"{misses} 场未能在 {lead_horizon_min:.0f} 分钟内连续报出"
                "（多为课间浓度没降到阈值以下，没有提前量可言）"] if misses else []),
    )


def _previous_above_index(samples: Sequence[Sample], before: int, c_th: float) -> int:
    """``before`` 之前最后一次"浓度仍 ≥ 阈值"的下一条索引（用于切分两段爬升）。"""
    for index in range(before - 1, -1, -1):
        value = samples[index].co2_ppm
        if value is None:
            continue
        if float(value) >= c_th:
            return index + 1
    return 0


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return 0.5 * (ordered[middle - 1] + ordered[middle])
