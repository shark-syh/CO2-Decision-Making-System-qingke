"""打开主页面时优先用 Edge / Chrome。

学校多媒体机的默认浏览器可能还是 IE11：它能打开 HTML，但不支持页面的
CSS 变量 / Grid 和现代 JS，结果就是白底、排版散掉、一直“等待首条数据”。
Python 端和浮层都是好的，问题只在于打开方式。
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import webbrowser
from ctypes import wintypes
from pathlib import Path

EDGE_REL = Path("Microsoft/Edge/Application/msedge.exe")
CHROME_REL = Path("Google/Chrome/Application/chrome.exe")

SW_RESTORE = 9


def _browser_roots() -> list[Path]:
    roots: list[Path] = []
    for key in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData"):
        value = os.environ.get(key)
        if value:
            roots.append(Path(value))
    return roots


def find_modern_browser(roots: list[Path] | None = None) -> Path | None:
    """返回第一个存在的 Edge/Chrome 可执行文件；都找不到返回 None。"""
    for root in roots if roots is not None else _browser_roots():
        for relative in (EDGE_REL, CHROME_REL):
            candidate = Path(root) / relative
            if candidate.is_file():
                return candidate
    return None


def open_url(url: str) -> str:
    """打开页面；返回实际用的方式，方便日志/提示。"""
    executable = find_modern_browser()
    if executable is not None:
        try:
            subprocess.Popen([str(executable), url], close_fds=True)
            return str(executable)
        except OSError:
            pass

    if sys.platform == "win32":
        try:
            os.startfile(f"microsoft-edge:{url}")  # type: ignore[attr-defined]
            return "microsoft-edge:"
        except OSError:
            pass

    webbrowser.open(url)
    return "default"


def visible_windows() -> list[tuple[int, str]]:
    """当前所有可见的顶层窗口 ``(hwnd, 标题)``；非 Windows 返回空列表。"""
    if sys.platform != "win32":
        return []

    user32 = ctypes.windll.user32
    found: list[tuple[int, str]] = []
    callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def _callback(hwnd, _lparam) -> bool:  # pragma: no cover - 只在 Windows 真实调用
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buffer = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buffer, length + 1)
                found.append((int(hwnd), buffer.value))
        return True

    user32.EnumWindows(callback_type(_callback), 0)
    return found


def match_window(windows: list[tuple[int, str]], keyword: str) -> int | None:
    """按标题关键字找窗口；找不到返回 ``None``。"""
    for hwnd, title in windows:
        if keyword in title:
            return hwnd
    return None


def _activate(hwnd: int) -> None:  # pragma: no cover - 只在 Windows 真实调用
    """把窗口提到前台。

    浮层是 ``WS_EX_NOACTIVATE``，点它不会让我们成为前台进程，
    直接 ``SetForegroundWindow`` 常被系统的前台锁拦下（只闪任务栏）。
    先把本线程挂到当前前台窗口的输入队列上，再切，成功率才高。
    """
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    user32.ShowWindow(hwnd, SW_RESTORE)

    foreground = user32.GetForegroundWindow()
    current_thread = kernel32.GetCurrentThreadId()
    foreground_thread = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
    attached = False
    if foreground_thread and foreground_thread != current_thread:
        attached = bool(user32.AttachThreadInput(current_thread, foreground_thread, True))
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(current_thread, foreground_thread, False)


def focus_window(keyword: str, *, windows=None, activate=None) -> bool:
    """把标题含 ``keyword`` 的已开窗口提到前台；找不到返回 False。

    为什么不用"再开一个标签"：同一个页面开两个标签，关掉一个不会触发
    浮层的自动退出，用户会以为程序没关。先把已有窗口提到前面更符合直觉。
    """
    candidates = visible_windows() if windows is None else windows
    hwnd = match_window(candidates, keyword)
    if hwnd is None:
        return False
    (activate or _activate)(hwnd)
    return True
