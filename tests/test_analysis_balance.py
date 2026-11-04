"""质量平衡反推的单元测试：已知 Q 反演、稳态法、衰减法、退化情形。

合成数据直接用质量平衡方程生成，所以"真值"是已知的：反推误差超过 10% 就算失败。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from math import exp

import pytest

from app.analysis.balance import fit_closed_dynamic, fit_decay, fit_steady_state
from app.protocol import Sample

BASE = datetime(2026, 11, 4, 8, 0, 0)
V = 179.0
C_OUT = 420.0
G = 0.019


def closed_room(n_person: int = 45, q_m3_h: float = 212.0, minutes: int = 120, c0: float = 520.0):
    """按 V·dC/dt = G·n − Q·(C − C_out) 生成闭窗段（60 s 一条，取整模拟传感器）。"""
    c = c0
    samples: list[Sample] = []
    for index in range(minutes + 1):
        samples.append(
            Sample(
                ts=BASE + timedelta(minutes=index),
                seq=index + 1,
                co2_ppm=int(round(c)),
                temp_c=21.0,
                rh_pct=45.0,
            )
        )
        c += (n_person * G * 1e6 - q_m3_h * (c - C_OUT)) / V / 60.0
    return samples


def decaying_room(tau_min: float = 10.0, minutes: int = 40, c0: float = 2000.0):
    samples: list[Sample] = []
    for index in range(minutes + 1):
        c = C_OUT + (c0 - C_OUT) * exp(-index / tau_min)
        samples.append(
            Sample(
                ts=BASE + timedelta(minutes=index),
                seq=index + 1,
                co2_ppm=int(round(c)),
                temp_c=21.0,
                rh_pct=45.0,
            )
        )
    return samples


def test_dynamic_fit_recovers_known_q() -> None:
    result = fit_closed_dynamic(closed_room(q_m3_h=212.0), c_out=C_OUT, volume=V)

    assert result.ok
    assert result.q_m3_h == pytest.approx(212.0, rel=0.10)
    assert result.n_person_est == pytest.approx(45.0, rel=0.15)
    assert result.r2 is not None and result.r2 > 0.95
    assert result.tau_min == pytest.approx(60.0 * V / 212.0, rel=0.10)


def test_dynamic_fit_other_q() -> None:
    result = fit_closed_dynamic(closed_room(q_m3_h=600.0), c_out=C_OUT, volume=V)
    assert result.q_m3_h == pytest.approx(600.0, rel=0.10)


def test_dynamic_fit_needs_enough_pairs() -> None:
    result = fit_closed_dynamic(closed_room(minutes=6), c_out=C_OUT, volume=V)
    assert result.q_m3_h is None
    assert "少于" in result.note


def test_dynamic_fit_rejects_rising_with_concentration() -> None:
    # 浓度不跟浓度差走（这里用一条常量线），斜率不为负，应判"不是闭窗稳定过程"
    samples = [
        Sample(ts=BASE + timedelta(minutes=index), seq=index + 1, co2_ppm=800, temp_c=21.0, rh_pct=45.0)
        for index in range(40)
    ]
    result = fit_closed_dynamic(samples, c_out=C_OUT, volume=V)
    assert result.q_m3_h is None or result.q_m3_h < 0


def test_steady_state_matches_hand_calculation() -> None:
    # ΔC = 400 ppm，45 人 → Q = 0.019 × 45 × 1e6 / 400
    result = fit_steady_state(820.0, n_person=45, c_out=C_OUT, g_person=G, volume=V)
    assert result.q_m3_h == pytest.approx(0.019 * 45 * 1e6 / 400, rel=1e-9)


def test_steady_state_requires_people_and_contrast() -> None:
    assert fit_steady_state(820.0, n_person=0).q_m3_h is None
    assert fit_steady_state(C_OUT + 0.5, n_person=45).q_m3_h is None


def test_decay_recovers_tau() -> None:
    result = fit_decay(decaying_room(tau_min=10.0), c_out=C_OUT, volume=V)

    assert result.ok
    assert result.tau_min == pytest.approx(10.0, rel=0.10)
    assert result.q_m3_h == pytest.approx(V / (10.0 / 60.0), rel=0.10)


def test_decay_rejects_flat_series() -> None:
    samples = [
        Sample(ts=BASE + timedelta(minutes=index), seq=index + 1, co2_ppm=900, temp_c=21.0, rh_pct=45.0)
        for index in range(40)
    ]
    result = fit_decay(samples, c_out=C_OUT, volume=V)
    assert result.q_m3_h is None
    assert "不足" in result.note or "没有下降" in result.note
