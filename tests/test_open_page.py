"""浮层左键"打开页面"的行为：页面已开就提到前台，没开才新开标签。

起因：老实现是"页面已开就 return"，但浮层能活着本身就说明页面开着，
于是左键永远没反应。这里把三种情形都固定下来。
"""

from __future__ import annotations

from app.browser import focus_window, match_window
from app.desktop import open_page_or_focus


class FakeHub:
    def __init__(self, subscribers: int) -> None:
        self._subscribers = subscribers

    def subscriber_count(self) -> int:
        return self._subscribers


def test_match_window_finds_by_title_keyword() -> None:
    windows = [(1, "记事本"), (2, "教室通风 · 实时监测 - Microsoft Edge"), (3, "设置")]
    assert match_window(windows, "教室通风") == 2


def test_match_window_returns_none_when_absent() -> None:
    assert match_window([(1, "记事本")], "教室通风") is None


def test_focus_window_activates_the_match() -> None:
    activated: list[int] = []
    assert focus_window("教室通风", windows=[(9, "教室通风 · 实时监测")], activate=activated.append)
    assert activated == [9]


def test_focus_window_returns_false_when_missing() -> None:
    activated: list[int] = []
    assert not focus_window("教室通风", windows=[(1, "记事本")], activate=activated.append)
    assert activated == []


def test_click_when_page_open_focuses_instead_of_reopening() -> None:
    opened: list[str] = []
    focused: list[str] = []

    result = open_page_or_focus(
        FakeHub(1),
        "http://127.0.0.1:8765/",
        focus=lambda title: focused.append(title) or True,
        open_page=lambda url: opened.append(url),
    )

    assert result == "focused"
    assert focused == ["教室通风"]
    assert opened == []


def test_click_when_page_closed_opens_a_new_tab() -> None:
    opened: list[str] = []
    focused: list[str] = []

    result = open_page_or_focus(
        FakeHub(0),
        "http://127.0.0.1:8765/",
        focus=lambda title: focused.append(title) or True,
        open_page=lambda url: opened.append(url),
    )

    assert result == "opened"
    assert opened == ["http://127.0.0.1:8765/"]
    assert focused == []


def test_click_when_focus_fails_still_opens() -> None:
    opened: list[str] = []

    result = open_page_or_focus(
        FakeHub(2),
        "http://127.0.0.1:8765/",
        focus=lambda title: False,
        open_page=lambda url: opened.append(url),
    )

    assert result == "opened"
    assert opened == ["http://127.0.0.1:8765/"]
