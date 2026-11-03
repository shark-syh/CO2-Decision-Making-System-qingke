"""config.ini 读写与校验（决策 D5）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.config import (
    DEFAULTS,
    config_path,
    load_settings,
    logs_dir,
    save_settings,
    validate_settings,
)


def test_missing_file_returns_defaults(tmp_path: Path) -> None:
    assert load_settings(tmp_path / "missing.ini") == DEFAULTS


def test_round_trip_keeps_all_fields(tmp_path: Path) -> None:
    path = tmp_path / "config.ini"
    values = {
        **DEFAULTS,
        "serial_port": "COM5",
        "baud": 9600,
        "replay": "D:/DATA/20261103.csv",
        "warn_ppm": 800,
        "alert_ppm": 1500,
        "aux_port": "COM6",
    }
    assert save_settings(values, path) == path

    loaded = load_settings(path)
    assert loaded == values
    text = path.read_text(encoding="utf-8")
    assert text.startswith("[app]")
    assert not text.startswith("\ufeff")


def test_corrupt_values_fall_back_to_defaults(tmp_path: Path) -> None:
    path = tmp_path / "config.ini"
    path.write_text(
        "[app]\nserial_port = COM7\nbaud = fast\nwarn_ppm = 3000\nalert_ppm = 1000\n",
        encoding="utf-8",
    )
    loaded = load_settings(path)
    assert loaded["serial_port"] == "COM7"
    assert loaded["baud"] == DEFAULTS["baud"]
    assert loaded["warn_ppm"] == DEFAULTS["warn_ppm"]
    assert loaded["alert_ppm"] == DEFAULTS["alert_ppm"]


def test_broken_ini_does_not_raise(tmp_path: Path) -> None:
    path = tmp_path / "config.ini"
    path.write_text("这不是 ini\n[app\nwarn_ppm=1", encoding="utf-8")
    assert load_settings(path) == DEFAULTS


@pytest.mark.parametrize(
    "payload",
    [
        {"warn_ppm": 2000, "alert_ppm": 1000},
        {"warn_ppm": 300, "alert_ppm": 2000},
        {"warn_ppm": 1000, "alert_ppm": 6000},
        {"warn_ppm": "一千", "alert_ppm": 2000},
        {"warn_ppm": 1000.5, "alert_ppm": 2000},
        {"warn_ppm": True, "alert_ppm": 2000},
        {"baud": 1},
    ],
)
def test_validate_rejects_bad_values(payload: dict) -> None:
    with pytest.raises(ValueError):
        validate_settings(payload)


def test_validate_merges_with_base_and_ignores_unknown_keys() -> None:
    base = {**DEFAULTS, "serial_port": "COM5", "aux_port": "COM6"}
    merged = validate_settings({"warn_ppm": 900, "alert_ppm": 1800, "extra": "x"}, base=base)
    assert merged["serial_port"] == "COM5"
    assert merged["aux_port"] == "COM6"
    assert merged["warn_ppm"] == 900
    assert merged["alert_ppm"] == 1800
    assert "extra" not in merged


def test_env_overrides_paths(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("VENT_CONFIG", str(tmp_path / "custom.ini"))
    monkeypatch.setenv("VENT_LOGS", str(tmp_path / "logs"))
    assert config_path() == tmp_path / "custom.ini"
    assert logs_dir() == tmp_path / "logs"
