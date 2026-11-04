"""三策略回放：同一批"工况与人数"下，比较固定开窗 / 单阈值报警 / 速率预测。

**这不是实测对比**。真实教室里不可能同时执行三种策略，所以做法是：
用实测数据标定房间参数（V、Q、τ），再用同一个房间模型把三种策略各跑一遍，
输出"如果当时按 B1/B2/P 做，会得到多少暴露剂量、开多少分钟窗"。

因此结果必须标注为**模型推演**；实测能提供的只有"实际发生了什么"（B0 基线）。
报告的写法是"在实测标定的模型上回放"，不是"我们做了三组对照实验"。

三种策略（交接 §8.6）：

| 编号 | 规则 | 参数 |
|---|---|---|
| B1 | 按课表固定开窗（现行做法），不看浓度 | ``breaks``：一天的分钟区间 |
| B2 | 浓度超过阈值才开，开满 ``hold_min`` 分钟 | 事后反应，有滞后 |
| P  | 速率预测：TTC ≤ ``lead_min`` 就提前开，开够"降到目标"的时长，并受温度预算约束 | 前馈 |

温度代价：每分钟开窗的理论温降 ``Q·ΔT_out/V``（K/h），乘 α 得预计室温降幅。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Sequence

from app.protocol import Sample

Occupancy = Callable[[datetime], int]


@dataclass(frozen=True)
class RoomParams:
    """房间与装置参数。默认值来自方案（179 m³、420 ppm、0.019 m³/(h·人)）。"""

    volume_m3: float = 179.0
    c_out_ppm: float = 420.0
    g_m3_h_person: float = 0.019
    q_closed_m3_h: float = 200.0
    q_open_m3_h: float = 1500.0
    alpha: float = 0.31          # 有效热容折算系数，应由 thermal.calibrate_alpha 标定
    delta_t_out_k: float = 10.0  # 室内外温差，来自现场记录

    def as_dict(self) -> dict:
        return {
            "V_m3": self.volume_m3,
            "c_out_ppm": self.c_out_ppm,
            "G_m3_h_person": self.g_m3_h_person,
            "q_closed_m3_h": self.q_closed_m3_h,
            "q_open_m3_h": self.q_open_m3_h,
            "alpha": self.alpha,
            "delta_t_out_k": self.delta_t_out_k,
        }


@dataclass(frozen=True)
class StrategySpec:
    name: str
    kind: str  # "fixed" | "threshold" | "predictive"
    hold_min: float = 10.0
    cooldown_min: float = 10.0
    lead_min: float = 10.0
    target_ratio: float = 0.85
    max_temp_drop_c: float = 2.0
    breaks: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class StrategyResult:
    name: str
    kind: str
    dose_ppm_h: float
    open_minutes: float
    n_openings: int
    mean_ppm: float
    peak_ppm: float
    min_ppm: float
    theory_drop_k: float
    est_temp_drop_c: float
    note: str = ""

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "kind": self.kind,
            "dose_ppm_h": self.dose_ppm_h,
            "open_minutes": self.open_minutes,
            "n_openings": self.n_openings,
            "mean_ppm": self.mean_ppm,
            "peak_ppm": self.peak_ppm,
            "min_ppm": self.min_ppm,
            "theory_drop_k": self.theory_drop_k,
            "est_temp_drop_c": self.est_temp_drop_c,
            "note": self.note,
        }


def default_specs(breaks: Sequence[tuple[int, int]]) -> list[StrategySpec]:
    """B1 用课表的课间；B2/P 与课表无关。"""
    return [
        StrategySpec(name="B1", kind="fixed", breaks=tuple(breaks)),
        StrategySpec(name="B2", kind="threshold", hold_min=10.0, cooldown_min=10.0),
        StrategySpec(name="P", kind="predictive", hold_min=10.0, cooldown_min=10.0, lead_min=10.0),
    ]


def replay_strategies(
    samples: Sequence[Sample],
    *,
    occupancy: Occupancy,
    c_th: float = 1000.0,
    params: RoomParams | None = None,
    specs: Sequence[StrategySpec] | None = None,
    window_min: float = 5.0,
) -> list[StrategyResult]:
    """把每种策略在"同一段起止时间 + 同一份人数曲线"上跑一遍。"""
    params = params or RoomParams()
    if params.volume_m3 <= 0 or params.q_closed_m3_h <= 0 or params.q_open_m3_h <= 0:
        raise ValueError("V / Q_closed / Q_open 必须为正")

    start, end, c0 = _anchor(samples)
    if specs is None:
        specs = default_specs(())
    return [
        _simulate(start, end, c0, occupancy, params, spec, c_th, window_min)
        for spec in specs
    ]


def _anchor(samples: Sequence[Sample]) -> tuple[datetime, datetime, float]:
    if len(samples) < 2:
        raise ValueError("样本不足 2 条，无法回放")
    initial = next((float(sample.co2_ppm) for sample in samples if sample.co2_ppm is not None), None)
    if initial is None:
        raise ValueError("整段没有有效 CO₂，无法回放")
    return samples[0].ts, samples[-1].ts, initial


@dataclass
class _State:
    open_until: int = -1
    last_close: int = -10**6
    n_openings: int = 0
    drop_k: float = 0.0

    def open(self, index: int, minutes: float) -> None:
        self.open_until = max(self.open_until, index + max(1, int(round(minutes))))

    def close(self, index: int) -> None:
        if self.open_until >= index:
            self.last_close = index


def _simulate(
    start: datetime,
    end: datetime,
    c0: float,
    occupancy: Occupancy,
    params: RoomParams,
    spec: StrategySpec,
    c_th: float,
    window_min: float,
) -> StrategyResult:
    total_minutes = max(int((end - start).total_seconds() // 60), 1)
    state = _State()
    history: list[float] = []
    c = max(c0, params.c_out_ppm)
    dose_ppm_h = 0.0
    open_minutes = 0.0
    theory_drop_k = 0.0
    values: list[float] = []
    was_open = False

    for index in range(total_minutes + 1):
        ts = start + timedelta(minutes=index)
        people = max(int(occupancy(ts)), 0)
        is_open = _decide(index, ts, c, people, history, state, params, spec, c_th, window_min, was_open)

        history.append(c)
        if len(history) > max(int(window_min) + 2, 8):
            history.pop(0)
        values.append(c)
        dose_ppm_h += max(c - c_th, 0.0) / 60.0
        if is_open:
            open_minutes += 1.0
            theory_drop_k += params.q_open_m3_h * params.delta_t_out_k / 60.0 / params.volume_m3
            state.drop_k += params.q_open_m3_h * params.delta_t_out_k / 60.0 / params.volume_m3
        if was_open and not is_open:
            state.close(index)
        if is_open and not was_open:
            state.n_openings += 1
        was_open = is_open

        # 一分钟后的浓度：显式欧拉，步长 1 min，与装置的 60 s 采样一致
        q = params.q_open_m3_h if is_open else params.q_closed_m3_h
        c += (people * params.g_m3_h_person * 1e6 - q * (c - params.c_out_ppm)) / params.volume_m3 / 60.0
        c = min(5000.0, max(400.0, c))

    values.append(c)
    return StrategyResult(
        name=spec.name,
        kind=spec.kind,
        dose_ppm_h=dose_ppm_h,
        open_minutes=open_minutes,
        n_openings=state.n_openings,
        mean_ppm=sum(values) / len(values),
        peak_ppm=max(values),
        min_ppm=min(values),
        theory_drop_k=theory_drop_k,
        est_temp_drop_c=params.alpha * theory_drop_k,
        note="" if spec.kind != "fixed" or spec.breaks else "B1 未提供课表，等价于一直关窗",
    )


def _decide(
    index: int,
    ts: datetime,
    c: float,
    people: int,
    history: Sequence[float],
    state: _State,
    params: RoomParams,
    spec: StrategySpec,
    c_th: float,
    window_min: float,
    was_open: bool,
) -> bool:
    if spec.kind == "fixed":
        minute_of_day = ts.hour * 60 + ts.minute
        return any(start <= minute_of_day < end for start, end in spec.breaks)

    if index <= state.open_until:
        return True

    if spec.kind == "threshold":
        if c >= c_th and index - state.last_close >= spec.cooldown_min:
            state.open(index, spec.hold_min)
            return True
        return False

    if spec.kind == "predictive":
        if c >= c_th and index - state.last_close >= spec.cooldown_min:
            state.open(index, _drop_duration(c, c_th, params, spec))
            return True
        if index - state.last_close < spec.cooldown_min:
            return False
        rate = _rate(history, window_min)
        if rate is None or rate <= 0:
            return False
        ttc = (c_th - c) / rate
        if ttc > spec.lead_min:
            return False
        state.open(index, _drop_duration(c, c_th, params, spec))
        return True

    raise ValueError(f"未知策略类型: {spec.kind}")


def _rate(history: Sequence[float], window_min: float) -> float | None:
    """历史末尾的简化斜率（ppm/min）；点不够就返回 None。"""
    span = max(int(round(window_min)), 2)
    if len(history) <= span:
        return None
    return (history[-1] - history[-1 - span]) / span


def _drop_duration(c_now: float, c_th: float, params: RoomParams, spec: StrategySpec) -> float:
    """按一阶衰减估"降到目标浓度需要开多久"。

    再按温度预算封顶：一次开窗的等效温降不超过 ``max_temp_drop_c``，
    免得为了压浓度把教室开成冰窖。
    """
    target = max(c_th * spec.target_ratio, params.c_out_ppm + 50.0)
    if c_now <= target:
        return 3.0
    tau_min = 60.0 * params.volume_m3 / params.q_open_m3_h
    ratio = (c_now - params.c_out_ppm) / (target - params.c_out_ppm)
    if ratio <= 1.0:
        return 3.0
    minutes = tau_min * math.log(ratio)

    per_minute_c = params.alpha * params.q_open_m3_h * params.delta_t_out_k / 60.0 / params.volume_m3
    if per_minute_c > 0:
        budget_min = spec.max_temp_drop_c / per_minute_c
        minutes = min(minutes, budget_min)
    return min(20.0, max(3.0, minutes))


def pareto_front(
    results: Sequence[StrategyResult],
    *,
    dose_key: str = "dose_ppm_h",
    cost_key: str = "open_minutes",
) -> list[str]:
    """返回非支配解的 ``name``：剂量更低、开窗时长更短，且至少一项严格更优。"""
    front: list[str] = []
    for candidate in results:
        c_dose = getattr(candidate, dose_key)
        c_cost = getattr(candidate, cost_key)
        dominated = any(
            other is not candidate
            and getattr(other, dose_key) <= c_dose
            and getattr(other, cost_key) <= c_cost
            and (getattr(other, dose_key) < c_dose or getattr(other, cost_key) < c_cost)
            for other in results
        )
        if not dominated:
            front.append(candidate.name)
    return front
