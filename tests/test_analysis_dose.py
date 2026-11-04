"""暴露剂量的单元测试：单位、断档、空值、边界。

手算基准：1200 ppm 持续 2 小时，阈值 1000 → 200 ppm × 2 h = 400 ppm·h。
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.analysis.dose import dose
from app.protocol import Sample

BASE = datetime(2026, 11, 4, 8, 0, 0)


def make(index: int, co2: float | None, *, step_min: float = 1.0) -> Sample:
    return Sample(
        ts=BASE + timedelta(minutes=index * step_min),
        seq=index + 1,
        co2_ppm=None if co2 is None else int(round(co2)),
        temp_c=21.0,
        rh_pct=45.0,
    )


def test_constant_above_threshold_matches_hand_calculation() -> None:
    samples = [make(index, 1200) for index in range(121)]  # 0..120 min
    result = dose(samples, c_th=1000)

    assert result.ppm_h == pytest.approx(400.0, rel=1e-9)
    assert result.above_minutes == pytest.approx(120.0, rel=1e-9)
    assert result.peak_ppm == 1200
    assert result.mean_ppm == pytest.approx(1200.0)
    assert result.coverage == pytest.approx(1.0)


def test_below_threshold_gives_zero_dose() -> None:
    samples = [make(index, 600) for index in range(31)]
    result = dose(samples, c_th=1000)

    assert result.ppm_h == 0.0
    assert result.above_minutes == 0.0
    assert result.peak_ppm == 600


def test_empty_co2_is_not_treated_as_zero() -> None:
    samples = [make(0, 1500), make(1, None), make(2, 1500)]
    result = dose(samples, c_th=1000)

    # 中间断了一条，只统计 0→1、2→? 都凑不成对，所以剂量为 0，
    # 而不是把空值当 0 算出一个"低剂量"。
    assert result.ppm_h == 0.0
    assert result.n_pairs == 0
    assert result.gaps_skipped == 0
    assert result.coverage == 0.0


def test_gap_larger_than_max_gap_is_skipped() -> None:
    samples = [make(0, 1500), make(1, 1500), make(20, 1500), make(21, 1500)]
    result = dose(samples, c_th=1000, max_gap_s=180)

    assert result.gaps_skipped == 1
    assert result.n_pairs == 2  # 0→1 与 20→21，跨 19 分钟那段不计
    assert result.ppm_h == pytest.approx(2 * 500 / 60, rel=1e-9)


def test_crossing_fraction_is_counted() -> None:
    # 从 900 线性升到 1100（20 ppm/min）：第 5 分钟穿过 1000，
    # 所以"超标时长"应为 5 分钟，剂量是这条超额三角的面积。
    samples = [make(index, 900 + 20 * index) for index in range(11)]
    result = dose(samples, c_th=1000)

    assert result.above_minutes == pytest.approx(5.0, rel=1e-9)
    assert result.ppm_h == pytest.approx(250 / 60, rel=1e-6)


def test_single_sample_is_safe() -> None:
    result = dose([make(0, 1200)], c_th=1000)
    assert result.ppm_h == 0.0
    assert result.span_hours == 0.0
    assert result.peak_ppm == 1200


def test_negative_threshold_rejected() -> None:
    with pytest.raises(ValueError):
        dose([make(0, 800)], c_th=-1)
