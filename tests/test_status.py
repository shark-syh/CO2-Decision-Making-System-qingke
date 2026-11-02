"""状态机测试：五个状态必须"到点就转"，不能靠 UI 里临时判断。"""

from __future__ import annotations

from app.status import (
    DEVICE_ERROR_LABELS,
    STATE_LABELS,
    State,
    StatusMachine,
)


def test_starts_without_source() -> None:
    machine = StatusMachine()
    assert machine.state_at(0) is State.NO_SOURCE
    assert machine.snapshot(0).label == "未连接数据源"


def test_waiting_grace_covers_three_minute_warmup() -> None:
    machine = StatusMachine()
    machine.attach(0)
    assert machine.state_at(0) is State.WAITING
    assert machine.state_at(199) is State.WAITING, "预热 3 分钟内不能报中断"
    assert machine.state_at(201) is State.STALE
    assert "仍无数据" in machine.snapshot(201).detail


def test_live_until_ninety_seconds() -> None:
    machine = StatusMachine()
    machine.attach(0)
    machine.on_sample(100)
    assert machine.state_at(110) is State.LIVE
    assert machine.snapshot(110).age_s == 10
    assert machine.state_at(190) is State.LIVE, "正好 90 s 仍算正常"
    assert machine.state_at(190.5) is State.STALE
    assert "没有新数据" in machine.snapshot(190.5).detail


def test_detach_then_reattach_waits_for_first_sample() -> None:
    machine = StatusMachine()
    machine.attach(0)
    machine.on_sample(10)
    machine.detach(20)
    assert machine.state_at(30) is State.OFFLINE

    machine.attach(40)
    assert machine.state_at(45) is State.WAITING, "重连后不能沿用上一次的样本时间"


def test_device_error_and_recovery() -> None:
    machine = StatusMachine()
    machine.attach(0)
    machine.on_sample(10)
    machine.on_device_error("SD_INIT", 11)

    snapshot = machine.snapshot(12)
    assert snapshot.state is State.ERROR
    assert snapshot.is_alert
    assert "存储卡初始化失败" in snapshot.detail

    machine.on_sample(60)
    assert machine.state_at(61) is State.LIVE, "收到下一条合法数据即恢复"


def test_three_bad_lines_turn_error() -> None:
    machine = StatusMachine()
    machine.attach(0)
    machine.on_sample(10)

    machine.on_bad_line(11)
    machine.on_bad_line(12)
    assert machine.state_at(13) is State.LIVE

    machine.on_bad_line(14)
    assert machine.state_at(15) is State.ERROR
    assert "连续 3 行" in machine.snapshot(15).detail

    machine.on_sample(20)
    assert machine.state_at(21) is State.LIVE


def test_unknown_device_error_still_alerts() -> None:
    machine = StatusMachine()
    machine.attach(0)
    machine.on_sample(10)
    machine.on_device_error("RTC_FAIL", 11)
    assert machine.state_at(12) is State.ERROR
    assert "未知错误" in machine.snapshot(12).detail


def test_every_state_has_a_label() -> None:
    assert set(STATE_LABELS) == set(State)
    assert set(DEVICE_ERROR_LABELS) == {"SD_INIT", "SD_WRITE", "CO2_TIMEOUT", "I2C_FAIL"}


def test_alert_flag_only_for_problems() -> None:
    machine = StatusMachine()
    machine.attach(0)
    machine.on_sample(10)
    assert not machine.snapshot(11).is_alert
    machine.detach(12)
    assert machine.snapshot(13).is_alert
