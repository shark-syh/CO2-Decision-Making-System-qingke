"""桌面浮层：无边框、始终置顶、点击不夺焦，只显示关键数据与状态。

这一层**不做动效**。它的职责是"贴在屏幕最上方、不打断正在做的事"，
动画交给网页（GSAP）；浮层越简单越不容易在别人电脑上出问题。
"""

from __future__ import annotations

import ctypes
import sys
from typing import Callable

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QMenu, QVBoxLayout, QWidget

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080
HWND_TOPMOST = -1
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010

TOP_MARGIN = 6


def top_center(available: QRect, width: int, height: int) -> QPoint:
    """在可用区域（已扣掉任务栏）顶部居中；屏幕过窄/过矮时贴边不越界。"""
    width = max(1, width)
    height = max(1, height)
    if available.width() <= width:
        x = available.left()
    else:
        x = available.left() + (available.width() - width) // 2

    y = available.top() + TOP_MARGIN
    if y + height > available.bottom() + 1:
        y = max(available.top(), available.bottom() + 1 - height)
    return QPoint(x, y)

COLORS = {
    "idle": "#6B7684",
    "ok": "#3DD68C",
    "warn": "#F5A524",
    "alert": "#F04452",
}

BORDERS = {
    "idle": "rgba(255, 255, 255, 26)",
    "ok": "rgba(255, 255, 255, 26)",
    "warn": "rgba(245, 165, 36, 180)",
    "alert": "rgba(240, 68, 82, 200)",
}

QSS = """
#pill {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 rgba(34, 37, 44, 235),
                                stop:1 rgba(16, 18, 22, 242));
    border: 1px solid @border@;
    border-radius: 19px;
}
#co2 {
    color: @color@;
    font-family: "Bahnschrift", "Segoe UI";
    font-size: 15px;
    font-weight: 600;
}
#temp {
    color: #C7D0DB;
    font-family: "Bahnschrift", "Segoe UI";
    font-size: 13px;
}
#sep {
    background: rgba(255, 255, 255, 40);
    min-width: 1px;
    max-width: 1px;
}
#dot {
    background: @color@;
    border-radius: 4px;
}
"""


class Island(QWidget):
    WIDTH = 176
    HEIGHT = 38

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("vent-island")
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFixedSize(self.WIDTH, self.HEIGHT)
        self.setCursor(Qt.PointingHandCursor)

        self.pill = QFrame(self)
        self.pill.setObjectName("pill")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.pill)

        inner = QHBoxLayout(self.pill)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(9)
        inner.setAlignment(Qt.AlignCenter)

        self.dot = QFrame(self.pill)
        self.dot.setObjectName("dot")
        self.dot.setFixedSize(8, 8)

        self.co2 = QLabel("CO₂ —", self.pill)
        self.co2.setObjectName("co2")

        self.sep = QFrame(self.pill)
        self.sep.setObjectName("sep")
        self.sep.setFixedSize(1, 12)

        self.temp = QLabel("—", self.pill)
        self.temp.setObjectName("temp")

        inner.addWidget(self.dot)
        inner.addWidget(self.co2)
        inner.addWidget(self.sep)
        inner.addWidget(self.temp)

        # 子控件不吃鼠标：点在文字、圆点或分割线上，都要算"点在浮层上"。
        # 否则只有点胶囊边缘那一圈空白才有反应，用户会以为左键坏了。
        for widget in (self.pill, self.dot, self.co2, self.sep, self.temp):
            widget.setAttribute(Qt.WA_TransparentForMouseEvents, True)

        self._sample: dict | None = None
        self._status: dict | None = None
        self._on_open_page: Callable[[], None] | None = None
        self._screen = None
        self._geometry_hook = None

        self._refresh()

        app = QGuiApplication.instance()
        if app is not None:
            app.primaryScreenChanged.connect(self._on_primary_changed)
            app.screenAdded.connect(self._on_screens_changed)
            app.screenRemoved.connect(self._on_screens_changed)
        self._bind_screen()

    # ---------------------------------------------------------------- 数据

    def set_open_page_callback(self, callback: Callable[[], None]) -> None:
        self._on_open_page = callback

    def update_sample(self, payload: dict) -> None:
        self._sample = payload
        self._refresh()

    def update_status(self, payload: dict) -> None:
        self._status = payload
        self._refresh()

    def _level(self) -> str:
        state = (self._status or {}).get("state")
        co2 = (self._sample or {}).get("co2")
        if state == "LIVE":
            if co2 is None:
                return "idle"
            if co2 >= 2000:
                return "alert"
            if co2 >= 1000:
                return "warn"
            return "ok"
        if state == "STALE":
            return "warn"
        if state in ("OFFLINE", "ERROR"):
            return "alert"
        return "idle"

    def _refresh(self) -> None:
        level = self._level()
        color = COLORS[level]
        co2 = (self._sample or {}).get("co2")
        temp = (self._sample or {}).get("temp")

        self.co2.setText("CO₂ —" if co2 is None else f"CO₂ {co2}")
        self.temp.setText("—" if temp is None else f"{temp:.1f}°")
        self.setStyleSheet(QSS.replace("@border@", BORDERS[level]).replace("@color@", color))

        status = self._status or {}
        detail = status.get("detail") or status.get("label") or "教室通风"
        self.setToolTip(f"{detail}\n点击打开数据页面 · 右键退出程序")

    # ---------------------------------------------------------------- 窗口

    def _bind_screen(self, screen=None) -> None:
        """跟随主屏变化；分辨率/DPI/任务栏变化时重新居中。"""
        if self._screen is not None and self._geometry_hook is not None:
            try:
                self._screen.availableGeometryChanged.disconnect(self._geometry_hook)
            except (RuntimeError, TypeError):
                pass

        target = screen if screen is not None else QGuiApplication.primaryScreen()
        self._screen = target
        self._geometry_hook = None
        if target is not None:
            self._geometry_hook = lambda *_: self._place()
            target.availableGeometryChanged.connect(self._geometry_hook)
        self._place()

    def _on_primary_changed(self, screen=None) -> None:
        self._bind_screen(screen)

    def _on_screens_changed(self, *_args) -> None:
        self._bind_screen()

    def _place(self) -> None:
        screen = self._screen if self._screen is not None else QGuiApplication.primaryScreen()
        if screen is None:
            return
        self.move(top_center(screen.availableGeometry(), self.WIDTH, self.HEIGHT))

    def showEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        super().showEvent(event)
        self._apply_native_styles()
        self._place()

    def _apply_native_styles(self) -> None:
        if sys.platform != "win32":
            return
        hwnd = int(self.winId())
        user32 = ctypes.windll.user32
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
        user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        if event.button() == Qt.LeftButton and self._on_open_page is not None:
            self._on_open_page()
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        menu = QMenu(self)
        if self._on_open_page is not None:
            menu.addAction("打开数据页面", self._on_open_page)
        menu.addAction("退出", QApplication.quit)
        menu.exec(event.globalPos())
