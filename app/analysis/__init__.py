"""离线分析与模型层（v1.0）。

这一层只做计算：输入 ``list[app.protocol.Sample]``，输出 dataclass 或纯 dict。
不读文件、不写日志、不碰 ``DataHub``、不 import PySide6——所以可以在 pytest 里
反复跑，也可以在报告里写"同一份数据跑出同一结果"。

模块分工（对应《作品架构与开发交接》§8）：

| 模块 | 内容 |
|---|---|
| :mod:`app.analysis.balance` | 质量平衡：闭窗回归反推 Q、稳态法、开窗衰减 τ |
| :mod:`app.analysis.rate` | 滑动窗口上升速率（最小二乘） |
| :mod:`app.analysis.predict` | TTC 预测、分级建议、历史命中评估 |
| :mod:`app.analysis.dose` | 暴露剂量 D（ppm·h） |
| :mod:`app.analysis.thermal` | 温度代价：降温速率、叠加平均、α 标定 |
| :mod:`app.analysis.replay` | 三策略回放（B1/B2/P）与帕累托前沿 |

红线（docs/decisions.md）：实时链路里不做这些计算；空值不插值、不补 0；
拟合不成立就返回 ``None`` 并说明原因，不编数。
"""

from __future__ import annotations

from app.analysis.balance import Balance, fit_closed_dynamic, fit_decay, fit_steady_state
from app.analysis.dose import DoseResult, dose
from app.analysis.predict import Prediction, evaluate, predict
from app.analysis.rate import Slope, fit_slope
from app.analysis.replay import (
    RoomParams,
    StrategyResult,
    pareto_front,
    replay_strategies,
)
from app.analysis.thermal import AlphaFit, StackPoint, ThermoEvent, calibrate_alpha, stack_events

__all__ = [
    "AlphaFit",
    "Balance",
    "DoseResult",
    "Prediction",
    "RoomParams",
    "Slope",
    "StackPoint",
    "StrategyResult",
    "ThermoEvent",
    "calibrate_alpha",
    "dose",
    "evaluate",
    "fit_closed_dynamic",
    "fit_decay",
    "fit_slope",
    "fit_steady_state",
    "pareto_front",
    "predict",
    "replay_strategies",
    "stack_events",
]
