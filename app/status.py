"""运行状态机：把"数据来没来、装置坏没坏"翻译成界面能直接显示的状态。

只有两个输入：时间（秒，建议用 ``time.monotonic()``）和事件（连上/断开/收到样本/坏行/装置报错）。
不碰 UI、不碰串口，方便单测。

预热期的特殊处理：装置上电后 3 分钟只打 ``# warmup``，所以"等待首条"的宽限期是 200 s，
不是 90 s；超过 200 s 仍无数据才转 ``STALE``。收到第一条之后按 90 s 判中断。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

SAMPLE_PERIOD_S = 60.0


class State(str, Enum):
    NO_SOURCE = "NO_SOURCE"
    WAITING = "WAITING"
    LIVE = "LIVE"
    STALE = "STALE"
    OFFLINE = "OFFLINE"
    ERROR = "ERROR"


STATE_LABELS: dict[State, str] = {
    State.NO_SOURCE: "未连接数据源",
    State.WAITING: "等待首条数据",
    State.LIVE: "正常接收",
    State.STALE: "数据中断",
    State.OFFLINE: "连接已断开",
    State.ERROR: "数据异常",
}

DEVICE_ERROR_LABELS: dict[str, str] = {
    "SD_INIT": "存储卡初始化失败",
    "SD_WRITE": "写卡失败",
    "CO2_TIMEOUT": "CO₂ 传感器超时",
    "I2C_FAIL": "I²C 设备失联",
}


@dataclass(frozen=True)
class StatusSnapshot:
    state: State
    label: str
    detail: str
    age_s: float | None
    last_sample_at: float | None
    bad_streak: int
    device_error: str | None

    @property
    def is_live(self) -> bool:
        return self.state is State.LIVE

    @property
    def is_alert(self) -> bool:
        return self.state in (State.STALE, State.OFFLINE, State.ERROR)


class StatusMachine:
    def __init__(
        self,
        *,
        stale_after: float = 1.5 * SAMPLE_PERIOD_S,
        waiting_after: float = 200.0,
        error_after: int = 3,
    ) -> None:
        self.stale_after = stale_after
        self.waiting_after = waiting_after
        self.error_after = error_after

        self._attached = False
        self._ever_attached = False
        self._attached_at = 0.0
        self._last_sample_at: float | None = None
        self._bad_streak = 0
        self._device_error: str | None = None

    # ---------------------------------------------------------- 事件

    def attach(self, now: float) -> None:
        """数据源已连接（串口打开成功 / 回放开始）。重连时重新等待首条。"""
        self._attached = True
        self._ever_attached = True
        self._attached_at = now
        self._last_sample_at = None
        self._bad_streak = 0
        self._device_error = None

    def detach(self, now: float) -> None:
        self._attached = False

    def on_sample(self, now: float) -> None:
        self._last_sample_at = now
        self._bad_streak = 0
        self._device_error = None

    def on_bad_line(self, now: float) -> None:
        self._bad_streak += 1

    def on_device_error(self, code: str, now: float) -> None:
        self._device_error = code

    # ---------------------------------------------------------- 判定

    def state_at(self, now: float) -> State:
        if not self._attached:
            return State.NO_SOURCE if not self._ever_attached else State.OFFLINE
        if self._device_error is not None:
            return State.ERROR
        if self._bad_streak >= self.error_after:
            return State.ERROR
        if self._last_sample_at is None:
            return State.WAITING if now - self._attached_at < self.waiting_after else State.STALE
        if now - self._last_sample_at > self.stale_after:
            return State.STALE
        return State.LIVE

    def snapshot(self, now: float) -> StatusSnapshot:
        state = self.state_at(now)
        age = None
        if self._last_sample_at is not None:
            age = max(0.0, now - self._last_sample_at)

        if state is State.NO_SOURCE:
            detail = "选择串口或打开一个 CSV 文件"
        elif state is State.WAITING:
            detail = "已连接，等待首条数据（装置预热约 3 分钟）"
        elif state is State.LIVE:
            detail = f"{age:.0f} 秒前更新" if age is not None else "正在接收"
        elif state is State.STALE:
            if age is None:
                elapsed = now - self._attached_at
                detail = f"已连接 {elapsed:.0f} 秒仍无数据（周期 60 秒）"
            else:
                detail = f"已 {age:.0f} 秒没有新数据（周期 60 秒）"
        elif state is State.OFFLINE:
            detail = "连接已断开，正在重试"
        else:
            if self._device_error is not None:
                label = DEVICE_ERROR_LABELS.get(self._device_error, "未知错误")
                detail = f"装置报告：{label}（{self._device_error}）"
            else:
                detail = f"连续 {self._bad_streak} 行无法解析，检查端口与波特率"

        return StatusSnapshot(
            state=state,
            label=STATE_LABELS[state],
            detail=detail,
            age_s=age,
            last_sample_at=self._last_sample_at,
            bad_streak=self._bad_streak,
            device_error=self._device_error,
        )
