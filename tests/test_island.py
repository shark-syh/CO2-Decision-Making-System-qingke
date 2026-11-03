"""浮层位置计算：顶部居中、任务栏与窄屏不越界。"""

from __future__ import annotations

from PySide6.QtCore import QRect

from app.island import TOP_MARGIN, top_center

WIDTH = 176
HEIGHT = 38


def test_centers_on_normal_screen() -> None:
    point = top_center(QRect(0, 0, 1920, 1040), WIDTH, HEIGHT)
    assert point.x() == (1920 - WIDTH) // 2
    assert point.y() == TOP_MARGIN


def test_respects_top_taskbar() -> None:
    point = top_center(QRect(0, 48, 1920, 1032), WIDTH, HEIGHT)
    assert point.y() == 48 + TOP_MARGIN
    assert point.x() == (1920 - WIDTH) // 2


def test_handles_narrow_screen() -> None:
    point = top_center(QRect(0, 0, 120, 600), WIDTH, HEIGHT)
    assert point.x() == 0
    assert point.y() == TOP_MARGIN


def test_clamps_on_short_screen() -> None:
    point = top_center(QRect(0, 0, 1920, 30), WIDTH, HEIGHT)
    assert point.y() == 0


def test_negative_origin_second_screen() -> None:
    point = top_center(QRect(-1920, 0, 1920, 1080), WIDTH, HEIGHT)
    assert point.x() == -1920 + (1920 - WIDTH) // 2
    assert point.y() == TOP_MARGIN
