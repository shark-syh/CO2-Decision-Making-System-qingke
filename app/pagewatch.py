"""页面在线检测：浏览器标签关掉后，桌面浮层一起退出。

不依赖页面 JS：直接用服务端 SSE 订阅数。刷新页面时 EventSource 会在 2 s 内重连，
所以只有连续 ``grace`` 秒没有任何订阅者才判定“页面真的关了”。
"""

from __future__ import annotations

import time
from typing import Callable, Protocol


class HubLike(Protocol):
    def subscriber_count(self) -> int: ...


class PageWatcher:
    def __init__(
        self,
        hub: HubLike,
        on_closed: Callable[[], None],
        *,
        grace: float = 3.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.hub = hub
        self.on_closed = on_closed
        self.grace = max(0.1, grace)
        self.clock = clock
        self.seen = False
        self.empty_since: float | None = None
        self.closed = False

    def poll(self) -> bool:
        """主线程定时调用；返回 True 表示已经触发退出。"""
        if self.closed:
            return True

        if self.hub.subscriber_count() > 0:
            self.seen = True
            self.empty_since = None
            return False

        if not self.seen:
            return False

        now = self.clock()
        if self.empty_since is None:
            self.empty_since = now
            return False

        if now - self.empty_since < self.grace:
            return False

        self.closed = True
        self.on_closed()
        return True
