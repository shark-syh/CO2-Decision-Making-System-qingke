"""浮层位置计算与左键打开网页。"""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, QRect, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.island import Island, TOP_MARGIN, top_center  # noqa: E402

WIDTH = 176
HEIGHT = 38


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


def _click(island: Island, button: Qt.MouseButton) -> None:
    event = QMouseEvent(
        QEvent.MouseButtonRelease,
        QPointF(5, 5),
        QPointF(5, 5),
        button,
        button,
        Qt.NoModifier,
    )
    island.mouseReleaseEvent(event)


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


def test_left_click_opens_the_page(qt_app) -> None:
    island = Island()
    calls: list[bool] = []
    island.set_open_page_callback(lambda: calls.append(True))

    _click(island, Qt.LeftButton)
    island.close()

    assert calls == [True]


def test_right_click_does_not_open_the_page(qt_app) -> None:
    island = Island()
    calls: list[bool] = []
    island.set_open_page_callback(lambda: calls.append(True))

    _click(island, Qt.RightButton)
    island.close()

    assert calls == []


def test_children_never_swallow_the_click(qt_app) -> None:
    """点在文字/圆点上也要算点在浮层上，否则用户会觉得左键坏了。"""
    island = Island()
    for widget in (island.pill, island.dot, island.co2, island.sep, island.temp):
        assert widget.testAttribute(Qt.WA_TransparentForMouseEvents)
    island.close()
