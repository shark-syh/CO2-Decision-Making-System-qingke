"""策略回放与帕累托前沿的测试。

重要前提：回放是**模型推演**。这里能验证的三件事：

1. 用样例自带课表回放 B1，应该复现实测曲线（同一模型，误差 < 5%）；
2. 预测型策略 P 的剂量不应高于固定开窗 B1（否则方法没意义）；
3. 帕累托支配关系的定义正确。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.analysis.dose import dose
from app.analysis.replay import (
    RoomParams,
    StrategyResult,
    default_specs,
    pareto_front,
    replay_strategies,
)
from app.dataset import load_samples
from app.protocol import Sample
from app.sim import SCHEDULE

FIXTURES = Path(__file__).resolve().parent / "fixtures"
BASE = datetime(2026, 11, 4, 8, 0, 0)


def sim_occupancy(ts: datetime) -> int:
    minute = ts.hour * 60 + ts.minute
    for start, end, people, _ in SCHEDULE:
        if start <= minute < end:
            return people
    return 0


def sim_breaks() -> list[tuple[int, int]]:
    return [(start, end) for start, end, _, window in SCHEDULE if window]


def test_replay_b1_reproduces_observed_curve() -> None:
    samples = load_samples(FIXTURES / "good_24h.csv")
    observed = dose(samples, c_th=1000.0)

    results = replay_strategies(
        samples,
        occupancy=sim_occupancy,
        c_th=1000.0,
        params=RoomParams(),
        specs=default_specs(sim_breaks()),
    )
    by_name = {result.name: result for result in results}

    assert by_name["B1"].dose_ppm_h == pytest.approx(observed.ppm_h, rel=0.05)
    assert by_name["B1"].open_minutes == pytest.approx(225.0, abs=1.0)


def test_predictive_beats_fixed_window_on_dose() -> None:
    samples = load_samples(FIXTURES / "good_24h.csv")
    results = replay_strategies(
        samples,
        occupancy=sim_occupancy,
        c_th=1000.0,
        params=RoomParams(),
        specs=default_specs(sim_breaks()),
    )
    by_name = {result.name: result for result in results}

    assert by_name["P"].dose_ppm_h < by_name["B1"].dose_ppm_h
    assert by_name["P"].peak_ppm < by_name["B1"].peak_ppm


def test_all_strategies_are_finite_and_positive_time() -> None:
    samples = load_samples(FIXTURES / "good_2h.csv")
    results = replay_strategies(
        samples,
        occupancy=lambda _: 45,
        c_th=1000.0,
        specs=default_specs([]),
    )
    assert len(results) == 3
    for result in results:
        assert result.dose_ppm_h >= 0
        assert result.open_minutes >= 0
        assert 400 <= result.min_ppm <= result.mean_ppm <= result.peak_ppm <= 5000
        assert result.est_temp_drop_c >= 0


def test_replay_requires_two_samples() -> None:
    single = [Sample(ts=BASE, seq=1, co2_ppm=600, temp_c=21.0, rh_pct=45.0)]
    with pytest.raises(ValueError):
        replay_strategies(single, occupancy=lambda _: 45)


def test_unknown_kind_raises() -> None:
    samples = [
        Sample(ts=BASE + timedelta(minutes=index), seq=index + 1, co2_ppm=600, temp_c=21.0, rh_pct=45.0)
        for index in range(10)
    ]
    from app.analysis.replay import StrategySpec

    with pytest.raises(ValueError):
        replay_strategies(
            samples,
            occupancy=lambda _: 45,
            specs=[StrategySpec(name="X", kind="magic")],
        )


def result(name: str, dose_value: float, minutes: float) -> StrategyResult:
    return StrategyResult(
        name=name,
        kind="fixed",
        dose_ppm_h=dose_value,
        open_minutes=minutes,
        n_openings=1,
        mean_ppm=800.0,
        peak_ppm=1200.0,
        min_ppm=500.0,
        theory_drop_k=1.0,
        est_temp_drop_c=0.3,
    )


def test_pareto_front_drops_dominated_points() -> None:
    a = result("A", 100.0, 100.0)   # 剂量低、时间短 → 前沿
    b = result("B", 120.0, 120.0)   # A 两项都更优 → 被支配
    c = result("C", 80.0, 200.0)    # 剂量更低但更费时 → 前沿
    assert set(pareto_front([a, b, c])) == {"A", "C"}


def test_pareto_front_keeps_equal_points() -> None:
    a = result("A", 100.0, 100.0)
    b = result("B", 100.0, 100.0)
    assert set(pareto_front([a, b])) == {"A", "B"}
