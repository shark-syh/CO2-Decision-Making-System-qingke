"""质量平衡：从实测曲线反推等效新风量 Q 与时间常数 τ。

单区质量平衡（研讨文档 §A、交接 §8.2）：

    V · dC/dt = G · n − Q · (C − C_out)

三种用法，互相校验，不互相替代：

1. **动态回归（闭窗段）**：把上式对 C 求导后是线性的——
   ``dC/dt = a + b·(C − C_out)``，其中 ``b = −Q/V``、``a = G·n·1e6/V``。
   对一段闭窗数据做回归，就能同时得到 Q 和"这一段大约有几个人"。
2. **稳态法（闭窗且浓度走平）**：``Q = G·n·1e6 / (C_ss − C_out)``。
3. **衰减法（开窗段）**：``C(t) = C_out + (C_0 − C_out)·e^(−t/τ)``，
   对 ``ln(C − C_out)`` 做线性回归得 τ，``Q = V/τ``。

单位约定：浓度 ppm、时间 h、风量 m³/h、容积 m³。所有 ``*_m3_h`` 都是 m³/h。

诚实性约定：拟合失败（R² 太低、浓度没在下降、样本不足）就返回带 ``note`` 的
``Balance(q_m3_h=None)``，**不拿一个凑出来的数糊过去**。报告的写法是
"这一段不满足闭窗稳定前提，已剔除"。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Sequence

from app.analysis.base import Fit, hours_between, ols
from app.protocol import Sample

ROOM_VOLUME_M3 = 179.0      # 7 × 8 × 3.2，实测后可改
C_OUT_PPM = 420.0           # 室外本底
G_PERSON_M3_H = 0.019       # 人均呼出率
DEFAULT_MIN_R2 = 0.5


@dataclass(frozen=True)
class Balance:
    """一次反推的结果。``q_m3_h is None`` 表示这段数据不能用，``note`` 说明原因。"""

    method: str
    q_m3_h: float | None
    tau_min: float | None
    r2: float | None
    n: int
    n_person_est: float | None
    c_out: float
    start: datetime | None = None
    end: datetime | None = None
    note: str = ""

    @property
    def ok(self) -> bool:
        return self.q_m3_h is not None

    def as_dict(self) -> dict:
        return {
            "method": self.method,
            "q_m3_h": self.q_m3_h,
            "tau_min": self.tau_min,
            "r2": self.r2,
            "n": self.n,
            "n_person_est": self.n_person_est,
            "c_out_ppm": self.c_out,
            "start": self.start.strftime("%Y-%m-%d %H:%M:%S") if self.start else None,
            "end": self.end.strftime("%Y-%m-%d %H:%M:%S") if self.end else None,
            "note": self.note,
        }


def _fail(method: str, note: str, n: int = 0, c_out: float = C_OUT_PPM) -> Balance:
    return Balance(method=method, q_m3_h=None, tau_min=None, r2=None, n=n, n_person_est=None,
                   c_out=c_out, note=note)


def fit_closed_dynamic(
    samples: Sequence[Sample],
    *,
    c_out: float = C_OUT_PPM,
    volume: float = ROOM_VOLUME_M3,
    g_person: float = G_PERSON_M3_H,
    max_gap_s: float = 180.0,
    min_pairs: int = 12,
    min_r2: float = DEFAULT_MIN_R2,
) -> Balance:
    """闭窗段动态回归：``dC/dt ~ a + b·(C − C_out)`` → ``Q = −b·V``。"""
    method = "closed_dynamic"
    if volume <= 0:
        raise ValueError("volume 必须为正")

    xs: list[float] = []
    ys: list[float] = []
    last_ts: datetime | None = None
    for previous, current in zip(samples, samples[1:]):
        if previous.co2_ppm is None or current.co2_ppm is None:
            continue
        dt_s = (current.ts - previous.ts).total_seconds()
        if dt_s <= 0 or dt_s > max_gap_s:
            continue
        midpoint = 0.5 * (previous.co2_ppm + current.co2_ppm) - c_out
        if midpoint <= 0:
            continue
        xs.append(midpoint)
        ys.append((current.co2_ppm - previous.co2_ppm) / (dt_s / 3600.0))
        last_ts = current.ts

    if len(xs) < min_pairs:
        return _fail(method, f"有效相邻点只有 {len(xs)} 对，少于 {min_pairs} 对", len(xs), c_out)

    fit = ols(xs, ys)
    if fit is None:
        return _fail(method, "浓度差没有变化，回归不可解", len(xs), c_out)
    if fit.slope >= 0:
        return _fail(
            method,
            "斜率不为负：浓度没有随浓度差下降，说明这段不是闭窗稳定过程",
            fit.n,
            c_out,
        )
    if fit.r2 < min_r2:
        return Balance(
            method=method,
            q_m3_h=-fit.slope * volume,
            tau_min=60.0 * volume / (-fit.slope * volume),
            r2=fit.r2,
            n=fit.n,
            n_person_est=_people_from_intercept(fit, volume, g_person),
            c_out=c_out,
            end=last_ts,
            note=f"R²={fit.r2:.2f} 偏低（<{min_r2}），仅作参考",
        )

    q = -fit.slope * volume
    return Balance(
        method=method,
        q_m3_h=q,
        tau_min=60.0 * volume / q if q > 0 else None,
        r2=fit.r2,
        n=fit.n,
        n_person_est=_people_from_intercept(fit, volume, g_person),
        c_out=c_out,
        end=last_ts,
    )


def fit_steady_state(
    c_ss_ppm: float,
    *,
    n_person: float,
    c_out: float = C_OUT_PPM,
    g_person: float = G_PERSON_M3_H,
    volume: float = ROOM_VOLUME_M3,
) -> Balance:
    """稳态法：``Q = G·n·1e6 / (C_ss − C_out)``。人数必须来自工况记录表。"""
    method = "steady_state"
    if n_person <= 0:
        return _fail(method, "人数必须为正，稳态法依赖工况记录", 1, c_out)
    delta = c_ss_ppm - c_out
    if delta <= 1.0:
        return _fail(method, f"稳态浓度 {c_ss_ppm:.0f} 与室外本底 {c_out:.0f} 几乎相等", 1, c_out)
    q = g_person * n_person * 1e6 / delta
    return Balance(
        method=method,
        q_m3_h=q,
        tau_min=60.0 * volume / q if q > 0 else None,
        r2=None,
        n=1,
        n_person_est=float(n_person),
        c_out=c_out,
    )


def fit_decay(
    samples: Sequence[Sample],
    *,
    c_out: float = C_OUT_PPM,
    volume: float = ROOM_VOLUME_M3,
    min_points: int = 8,
    min_drop_ppm: float = 150.0,
    min_r2: float = DEFAULT_MIN_R2,
) -> Balance:
    """开窗衰减段：对 ``ln(C − C_out)`` 回归得 τ，``Q = V/τ``。"""
    method = "decay"
    rows = [
        (sample.ts, float(sample.co2_ppm))
        for sample in samples
        if sample.co2_ppm is not None and sample.co2_ppm > c_out + 30.0
    ]
    if len(rows) < min_points:
        return _fail(method, f"高于本底 30 ppm 的点只有 {len(rows)} 个，少于 {min_points}", len(rows), c_out)

    drop = rows[0][1] - rows[-1][1]
    if drop < min_drop_ppm:
        return _fail(method, f"首尾只降了 {drop:.0f} ppm，不足 {min_drop_ppm:.0f} ppm", len(rows), c_out)

    base = rows[0][0]
    xs = [hours_between(base, ts) for ts, _ in rows]
    ys = [math.log(value - c_out) for _, value in rows]
    fit: Fit | None = ols(xs, ys)
    if fit is None:
        return _fail(method, "回归不可解", len(rows), c_out)
    if fit.slope >= 0:
        return _fail(method, "对数浓度没有下降，这段不是衰减过程", fit.n, c_out)
    if fit.r2 < min_r2:
        return _fail(method, f"对数回归 R²={fit.r2:.2f}，低于 {min_r2}", fit.n, c_out)

    tau_h = -1.0 / fit.slope
    tau_min = tau_h * 60.0
    q = volume / tau_h
    return Balance(
        method=method,
        q_m3_h=q,
        tau_min=tau_min,
        r2=fit.r2,
        n=fit.n,
        n_person_est=None,
        c_out=c_out,
        start=rows[0][0],
        end=rows[-1][0],
    )


def _people_from_intercept(fit: Fit, volume: float, g_person: float) -> float | None:
    """截距 ``a = G·n·1e6/V`` → 人数；负截距说明这段在掉浓度，不给人。"""
    if g_person <= 0:
        return None
    people = fit.intercept * volume / (g_person * 1e6)
    return people if people > 0 else None
