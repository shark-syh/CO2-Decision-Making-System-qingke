"""打开主页面时优先用 Edge / Chrome。

学校多媒体机的默认浏览器可能还是 IE11：它能打开 HTML，但不支持页面的
CSS 变量 / Grid 和现代 JS，结果就是白底、排版散掉、一直“等待首条数据”。
Python 端和浮层都是好的，问题只在于打开方式。
"""

from __future__ import annotations

import os
import subprocess
import sys
import webbrowser
from pathlib import Path

EDGE_REL = Path("Microsoft/Edge/Application/msedge.exe")
CHROME_REL = Path("Google/Chrome/Application/chrome.exe")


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
