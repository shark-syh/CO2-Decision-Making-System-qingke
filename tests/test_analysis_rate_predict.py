"""速率与 TTC 的单元测试：斜率还原、退化情形、历史评估的提前量。"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.analysis.predict import (
    REASON_EXCEEDED,
    REASON_INSUFFICIENT,
    REASON_NOT_RISING,
    evaluate,
    predict,
)
from app.analysis.rate import fit_slope
from app.protocol import Sample

BASE = datetime(2026, 11, 4, 8, 0, 0)


def series(values, *, step_min: float = 1.0, start: datetime = BASE) -> list[Sample]:
    return [
        Sample(
            ts=start + timedelta(minutes=index * step_min),
            seq=index + 1,
            co2_ppm=None if value is None else int(round(value)),
            temp_c=21.0,
            rh_pct=45.0,
        )
        for index, value in enumerate(values)
    ]


def ramp(start_value: float, rate: float, minutes: float, *, step_min: float = 1.0) -> list[Sample]:
    count = int(round(minutes / step_min)) + 1
    return series([start_value + rate * index * step_min for index in range(count)], step_min=step_min)


# ------------------------------------------------------------------ 斜率


def test_slope_recovers_exact_ramp() -> None:
    samples = ramp(500, 10.0, 20)
    slope = fit_slope(samples, window_min=10)

    assert slope is not None
    assert slope.ppm_per_min == pytest.approx(10.0, rel=1e-6)
    assert slope.r2 == pytest.approx(1.0)
    assert slope.ppm_per_hour == pytest.approx(600.0, rel=1e-6)
    assert slope.n == 11


def test_slope_needs_enough_points() -> None:
    samples = ramp(500, 10.0, 3)  # 4 个点，少于默认 5
    assert fit_slope(samples, window_min=10) is None


def test_flat_series_has_zero_slope() -> None:
    slope = fit_slope(series([800] * 15), window_min=10)
    assert slope is not None
    assert slope.ppm_per_min == pytest.approx(0.0)
    assert slope.low_confidence is False


def test_empty_values_are_ignored() -> None:
    samples = series([500, 510, None, 530, 540, 550, 560, 570, 580, 590, 600])
    slope = fit_slope(samples, window_min=10)
    assert slope is not None
    assert slope.n == 10
    assert slope.ppm_per_min == pytest.approx(10.0, rel=1e-6)


def test_window_uses_only_recent_samples() -> None:
    samples = series([400] * 21 + [600 + 20 * index for index in range(1, 11)])
    slope = fit_slope(samples, window_min=5)
    assert slope is not None
    assert slope.ppm_per_min == pytest.approx(20.0, rel=0.05)


# ------------------------------------------------------------------ TTC


def test_ttc_matches_hand_calculation() -> None:
    samples = ramp(780, 20.0, 10)  # 现在 980，20 ppm/min
    prediction = predict(samples, c_th=1000, window_min=10)

    assert prediction.reason == "ok"
    assert prediction.c_now == 980
    assert prediction.ttc_min == pytest.approx(1.0, rel=0.05)
    assert prediction.action == "立即通风"


def test_prediction_flags_insufficient_data() -> None:
    prediction = predict(series([900, 910]), c_th=1000, window_min=10)
    assert prediction.reason == REASON_INSUFFICIENT
    assert prediction.ttc_min is None
    assert prediction.action == "数据不足"


def test_prediction_when_already_exceeded() -> None:
    prediction = predict(ramp(1100, 5.0, 10), c_th=1000, window_min=10)
    assert prediction.reason == REASON_EXCEEDED
    assert prediction.ttc_min == 0.0
    assert prediction.action == "立即通风"


def test_prediction_when_not_rising() -> None:
    prediction = predict(series([900] * 15), c_th=1000, window_min=10)
    assert prediction.reason == REASON_NOT_RISING
    assert prediction.ttc_min is None
    assert prediction.action == "无需通风"


def test_low_r2_is_flagged_but_value_kept() -> None:
    noisy = [900, 1000, 880, 1020, 900, 1040, 920, 1060, 940, 1080, 900]
    prediction = predict(series(noisy), c_th=1500, window_min=10)
    assert prediction.reason == "ok"
    assert prediction.low_confidence is True
    assert prediction.ttc_min is not None


# ------------------------------------------------------------------ 历史评估


def test_evaluate_finds_lead_time_on_a_step() -> None:
    # 前 20 分钟平在 500，之后 20 ppm/min 爬 30 分钟（第 25 分钟破 1000）
    samples = series([500] * 21 + [500 + 20 * index for index in range(1, 31)])
    result = evaluate(samples, c_th=1000, window_min=5, lead_horizon_min=15)

    assert result.n_events == 1
    assert result.n_used == 1
    assert result.lead_time_min is not None
    assert 1.0 <= result.lead_time_min <= 15.0
    assert result.mae_min is not None and result.mae_min < 10.0
    assert result.hit_rate == 1.0


def test_evaluate_without_crossings_says_so() -> None:
    result = evaluate(series([500] * 30), c_th=1000)
    assert result.n_events == 0
    assert result.lead_time_min is None
    assert result.notes
