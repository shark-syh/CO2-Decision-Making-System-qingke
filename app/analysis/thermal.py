"""温度代价：降温速率、事件叠加平均、有效热容系数 α 的标定。

研讨文档 §C 给了三条结论，这个模块就是按它们实现的：

1. **理论式会高估 3–5 倍**：只算空气热容的话，开窗 10 分钟能算出降 7.4 ℃，
   实际只有 1–3 ℃。所以不直接用理论式，改成

       ΔT_obs = α · (Q · ΔT_out · t / V)

   用自己采到的多次开窗事件回归出 ``α``。``α`` 是"有效热容折算系数"的反面，
   小于 1 是正常的（家具、墙体、地面在短时间内当热源）。

2. **单次信号可能淹没在噪声里**：DHT/ SHT 的 ±0.5 ℃ 精度，对 1–3 ℃ 的事件
   只够看个大概。所以提供 :func:`stack_events`：把多次事件按开窗时刻对齐、
   求平均曲线，噪声按 √n 下降。

3. **不测绝对温差也可以**：:func:`down_rate` 给的是开窗段 ``dT/dt``（℃/min），
   是一个抗噪的观测量；报告里同时给"降温速率"和"预计温降"两种口径。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Sequence

from app.analysis.base import Fit, co2_points, interpolate_at, ols, temp_points
from app.protocol import Sample

DEFAULT_VOLUME_M3 = 179.0


@dataclass(frozen=True)
class Span:
    """一段时间区间（左闭右开，按样本时间界定）。"""

    start: datetime
    end: datetime

    @property
    def minutes(self) -> float:
        return (self.end - self.start).total_seconds() / 60.0

    @property
    def hours(self) -> float:
        return self.minutes / 60.0

    def contains(self, ts: datetime) -> bool:
        return self.start <= ts < self.end

    def as_dict(self) -> dict:
        return {
            "start": self.start.strftime("%Y-%m-%d %H:%M:%S"),
            "end": self.end.strftime("%Y-%m-%d %H:%M:%S"),
            "minutes": self.minutes,
        }


def find_decay_spans(
    samples: Sequence[Sample],
    *,
    min_rate_ppm_per_min: float = -6.0,
    min_minutes: float = 4.0,
    smooth_points: int = 5,
) -> list[Span]:
    """用 CO₂ 的快速下降来定位"开窗通风"事件。

    判据：最近 5 个点（约 4 分钟）的斜率 ≤ ``min_rate_ppm_per_min`` 且连续。
    为什么用 CO₂ 而不是温度定位：开窗时 CO₂ 掉几百 ppm，信噪比远高于温度。
    """
    points = co2_points(samples)
    if len(points) < smooth_points + 1:
        return []

    flags: list[bool] = []
    for index in range(len(points)):
        start = max(0, index - smooth_points + 1)
        chunk = points[start : index + 1]
        if len(chunk) < 3:
            flags.append(False)
            continue
        fit = ols([point[0] for point in chunk], [point[1] for point in chunk])
        flags.append(bool(fit and fit.slope <= min_rate_ppm_per_min))

    spans: list[Span] = []
    index = 0
    times = [sample.ts for sample in samples if sample.co2_ppm is not None]
    while index < len(flags):
        if not flags[index]:
            index += 1
            continue
        end = index
        while end + 1 < len(flags) and flags[end + 1]:
            end += 1
        first = max(0, index - 1)          # 把峰值那一点也算进去
        last = min(len(times) - 1, end + 1)
        span = Span(times[first], times[last])
        if span.minutes >= min_minutes:
            if spans and (span.start - spans[-1].end).total_seconds() <= 120:
                spans[-1] = Span(spans[-1].start, span.end)
            else:
                spans.append(span)
        index = end + 1
    return spans


def down_rate(samples: Sequence[Sample], span: Span) -> Fit | None:
    """一段区间内的温度斜率（℃/min，负值表示在降温）。"""
    chunk = [sample for sample in samples if span.contains(sample.ts)]
    points = temp_points(chunk, origin=span.start)
    if len(points) < 3:
        return None
    return ols([point[0] for point in points], [point[1] for point in points])


@dataclass(frozen=True)
class StackPoint:
    minute: float
    delta_c: float
    n: int

    def as_dict(self) -> dict:
        return {"minute": self.minute, "delta_c": self.delta_c, "n": self.n}


def stack_events(
    samples: Sequence[Sample],
    spans: Sequence[Span],
    *,
    pre_min: float = 5.0,
    post_min: float = 15.0,
    step_min: float = 1.0,
) -> list[StackPoint]:
    """把多次开窗事件按开窗时刻对齐，输出平均温降曲线（相对基线）。"""
    if step_min <= 0:
        raise ValueError("step_min 必须为正")
    curves: list[list[float | None]] = []
    grid = align_grid(pre_min, post_min, step_min)

    for span in spans:
        chunk = [sample for sample in samples if sample.temp_c is not None]
        points = temp_points(chunk, origin=span.start)
        if not points:
            continue
        baseline_values = [
            value for minute, value in points if -pre_min <= minute < -step_min / 2
        ]
        if not baseline_values:
            continue
        baseline = sum(baseline_values) / len(baseline_values)
        curve: list[float | None] = []
        for minute in grid:
            value = interpolate_at(points, minute, tolerance=max(0.75 * step_min, 1.0))
            curve.append(None if value is None else value - baseline)
        curves.append(curve)

    if not curves:
        return []

    result: list[StackPoint] = []
    for column, minute in enumerate(grid):
        values = [curve[column] for curve in curves if curve[column] is not None]
        if not values:
            continue
        result.append(StackPoint(minute=minute, delta_c=sum(values) / len(values), n=len(values)))
    return result


@dataclass(frozen=True)
class ThermoEvent:
    """一次开窗事件的温度账单。``q_m3_h`` / ``delta_t_out_k`` 来自反推与现场记录。"""

    span: Span
    drop_c: float
    rate_c_per_min: float | None
    q_m3_h: float | None = None
    delta_t_out_k: float | None = None

    @property
    def drop_per_10min_c(self) -> float:
        return self.drop_c * (10.0 / self.span.minutes) if self.span.minutes > 0 else 0.0

    def theory_drop_c(self, volume: float) -> float | None:
        """理论温降 ``Q·ΔT·t/V``（只算空气热容）。"""
        if self.q_m3_h is None or self.delta_t_out_k is None or volume <= 0:
            return None
        return self.q_m3_h * self.delta_t_out_k * self.span.hours / volume

    def as_dict(self, volume: float = DEFAULT_VOLUME_M3) -> dict:
        return {
            "span": self.span.as_dict(),
            "drop_c": self.drop_c,
            "drop_per_10min_c": self.drop_per_10min_c,
            "rate_c_per_min": self.rate_c_per_min,
            "q_m3_h": self.q_m3_h,
            "delta_t_out_k": self.delta_t_out_k,
            "theory_drop_c": self.theory_drop_c(volume),
        }


def build_events(
    samples: Sequence[Sample],
    spans: Sequence[Span],
    *,
    q_m3_h: float | None = None,
    delta_t_out_k: float | None = None,
) -> list[ThermoEvent]:
    """把区间变成带温降的事件；温度点不足的区间直接丢弃。"""
    events: list[ThermoEvent] = []
    for span in spans:
        chunk = [sample for sample in samples if span.contains(sample.ts) and sample.temp_c is not None]
        if len(chunk) < 3:
            continue
        last = float(chunk[-1].temp_c)  # type: ignore[arg-type]
        peak = max(float(sample.temp_c) for sample in chunk)  # type: ignore[arg-type]
        drop = max(peak - last, 0.0)
        fit = down_rate(chunk, span)
        events.append(
            ThermoEvent(
                span=span,
                drop_c=drop,
                rate_c_per_min=fit.slope if fit else None,
                q_m3_h=q_m3_h,
                delta_t_out_k=delta_t_out_k,
            )
        )
    return events


@dataclass(frozen=True)
class AlphaFit:
    """有效热容系数。``alpha is None`` 表示事件不足或缺少 Q/温差记录。"""

    alpha: float | None
    r2: float | None
    n: int
    note: str = ""
    points: list[tuple[float, float]] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "alpha": self.alpha,
            "r2": self.r2,
            "n": self.n,
            "note": self.note,
            "points": [{"theory_drop_c": x, "observed_drop_c": y} for x, y in self.points],
        }


def calibrate_alpha(
    events: Sequence[ThermoEvent],
    *,
    volume: float = DEFAULT_VOLUME_M3,
    min_events: int = 3,
) -> AlphaFit:
    """过原点回归 ``ΔT_obs = α · ΔT_theory``，得到 α 与拟合优度。"""
    points: list[tuple[float, float]] = []
    for event in events:
        theory = event.theory_drop_c(volume)
        if theory is None or theory <= 0:
            continue
        points.append((theory, event.drop_c))

    if len(points) < min_events:
        return AlphaFit(
            alpha=None,
            r2=None,
            n=len(points),
            note=f"可用于标定的事件只有 {len(points)} 次（需要 ≥{min_events} 次），"
                 "且每次都要有 Q 与室内外温差记录",
            points=points,
        )

    sxx = sum(x * x for x, _ in points)
    sxy = sum(x * y for x, y in points)
    if sxx <= 1e-12:
        return AlphaFit(None, None, len(points), "理论温降全为 0，无法标定", points)
    alpha = sxy / sxx

    syy = sum(y * y for _, y in points)
    ss_res = sum((y - alpha * x) ** 2 for x, y in points)
    r2 = 1.0 - ss_res / syy if syy > 1e-12 else 0.0
    return AlphaFit(alpha=alpha, r2=max(0.0, min(1.0, r2)), n=len(points),
                    note="" if alpha < 1.0 else "α ≥ 1，与热惯性预期相反，检查温差或风量口径",
                    points=points)


def median_drop_per_10min(events: Sequence[ThermoEvent]) -> float | None:
    if not events:
        return None
    values = sorted(event.drop_per_10min_c for event in events)
    middle = len(values) // 2
    if len(values) % 2:
        return values[middle]
    return 0.5 * (values[middle - 1] + values[middle])


def align_grid(pre_min: float, post_min: float, step_min: float) -> list[float]:
    """叠加曲线的标准时间轴（供画图与测试复用）。"""
    steps = int(round((pre_min + post_min) / step_min))
    return [-pre_min + index * step_min for index in range(steps + 1)]


def span_from_times(start: datetime, minutes: float) -> Span:
    return Span(start=start, end=start + timedelta(minutes=minutes))
