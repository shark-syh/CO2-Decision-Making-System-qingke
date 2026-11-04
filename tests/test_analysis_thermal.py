"""温度代价的单元测试：事件定位、叠加平均、α 标定。"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.analysis.thermal import (
    Span,
    ThermoEvent,
    build_events,
    calibrate_alpha,
    find_decay_spans,
    median_drop_per_10min,
    stack_events,
)
from app.protocol import Sample

BASE = datetime(2026, 11, 4, 8, 0, 0)


def make(index: int, co2: float, temp: float) -> Sample:
    return Sample(
        ts=BASE + timedelta(minutes=index),
        seq=index + 1,
        co2_ppm=int(round(co2)),
        temp_c=round(temp, 1),
        rh_pct=45.0,
    )


def test_find_decay_spans_locates_the_drop() -> None:
    samples = []
    for index in range(60):
        if index < 20:
            co2, temp = 1800, 21.0
        elif index < 35:
            co2, temp = 1800 - 70 * (index - 19), 21.0 - 0.08 * (index - 19)
        else:
            co2, temp = 700, 19.8
        samples.append(make(index, co2, temp))

    spans = find_decay_spans(samples)
    assert len(spans) == 1
    assert spans[0].minutes >= 10
    assert abs((spans[0].start - BASE).total_seconds() / 60 - 19) <= 2


def test_stack_events_averages_relative_drop() -> None:
    def event(offset: int, drop_per_min: float) -> list[Sample]:
        return [
            make(index, 1500, 21.0 - drop_per_min * max(0, index - offset))
            for index in range(40)
        ]

    events = [
        Span(BASE + timedelta(minutes=5), BASE + timedelta(minutes=20)),
        Span(BASE + timedelta(minutes=5), BASE + timedelta(minutes=20)),
    ]
    samples = event(5, 0.1)
    curve = stack_events(samples, events, pre_min=3, post_min=10)

    assert curve
    zero = next(point for point in curve if point.minute == 0)
    assert zero.delta_c == pytest.approx(0.0, abs=1e-9)
    at_ten = next(point for point in curve if point.minute == 10)
    assert at_ten.delta_c == pytest.approx(-1.0, abs=0.05)
    assert at_ten.n == 2


def test_calibrate_alpha_recovers_known_coefficient() -> None:
    volume = 179.0
    # theory = Q·ΔT·t/V；取三组不同时长，观测温降 = 0.35 × theory
    spans = [
        Span(BASE, BASE + timedelta(minutes=10)),
        Span(BASE + timedelta(hours=1), BASE + timedelta(hours=1, minutes=20)),
        Span(BASE + timedelta(hours=2), BASE + timedelta(hours=2, minutes=15)),
    ]
    events = []
    for span in spans:
        theory = 1500.0 * 10.0 * span.hours / volume
        events.append(
            ThermoEvent(
                span=span,
                drop_c=0.35 * theory,
                rate_c_per_min=None,
                q_m3_h=1500.0,
                delta_t_out_k=10.0,
            )
        )
    fit = calibrate_alpha(events, volume=volume, min_events=3)

    assert fit.alpha == pytest.approx(0.35, rel=1e-6)
    assert fit.r2 == pytest.approx(1.0)


def test_calibrate_alpha_needs_enough_events() -> None:
    fit = calibrate_alpha([], volume=179.0)
    assert fit.alpha is None
    assert "3" in fit.note


def test_build_events_and_median_drop() -> None:
    samples = []
    for index in range(30):
        temp = 21.0 if index < 5 else 21.0 - 0.1 * (index - 5)
        samples.append(make(index, 1500 - 20 * index, temp))
    spans = [Span(BASE + timedelta(minutes=5), BASE + timedelta(minutes=25))]

    events = build_events(samples, spans, q_m3_h=1500.0, delta_t_out_k=10.0)
    assert len(events) == 1
    assert events[0].drop_c == pytest.approx(1.9, abs=0.05)
    assert events[0].drop_per_10min_c == pytest.approx(1.9 * 10 / 20, abs=0.05)
    assert events[0].theory_drop_c(179.0) == pytest.approx(1500 * 10 * (20 / 60) / 179, rel=1e-6)
    assert median_drop_per_10min(events) == pytest.approx(0.95, abs=0.05)
