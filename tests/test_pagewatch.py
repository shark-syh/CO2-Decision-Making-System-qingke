"""页面关闭 → 浮层退出 的判定逻辑。"""

from __future__ import annotations

from app.pagewatch import PageWatcher


class FakeHub:
    def __init__(self) -> None:
        self.count = 0

    def subscriber_count(self) -> int:
        return self.count


def test_never_quits_when_no_page_ever_connected() -> None:
    hub = FakeHub()
    closed: list[int] = []
    now = [0.0]
    watcher = PageWatcher(hub, lambda: closed.append(1), grace=5, clock=lambda: now[0])

    for second in range(20):
        now[0] = float(second)
        assert watcher.poll() is False

    assert closed == []


def test_quits_only_after_grace_when_page_is_gone() -> None:
    hub = FakeHub()
    closed: list[int] = []
    now = [0.0]
    watcher = PageWatcher(hub, lambda: closed.append(1), grace=5, clock=lambda: now[0])

    hub.count = 1
    now[0] = 1.0
    assert watcher.poll() is False
    assert watcher.seen is True

    hub.count = 0
    now[0] = 2.0
    assert watcher.poll() is False  # 开始计时
    now[0] = 6.9
    assert watcher.poll() is False  # 还差 0.1s
    now[0] = 7.0
    assert watcher.poll() is True
    assert closed == [1]

    # 已触发后不重复回调
    assert watcher.poll() is True
    assert closed == [1]


def test_reconnect_resets_the_grace_timer() -> None:
    hub = FakeHub()
    closed: list[int] = []
    now = [0.0]
    watcher = PageWatcher(hub, lambda: closed.append(1), grace=5, clock=lambda: now[0])

    hub.count = 1
    now[0] = 0.0
    watcher.poll()

    hub.count = 0
    now[0] = 1.0
    watcher.poll()

    hub.count = 1  # 页面刷新的 2s 内重连
    now[0] = 3.0
    watcher.poll()
    assert watcher.empty_since is None

    hub.count = 0
    now[0] = 4.0
    watcher.poll()
    now[0] = 8.9
    assert watcher.poll() is False
    now[0] = 9.0
    assert watcher.poll() is True
    assert closed == [1]
