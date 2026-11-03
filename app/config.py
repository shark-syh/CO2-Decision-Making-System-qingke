"""本地配置：``config.ini``。

决策 D5：配置写在 exe 同目录，UTF-8，不写注册表、不开机自启。
开发态（未打包）放在仓库根目录；打包后放在 exe 旁边，U 盘拷走即可用。

只保存"可移植的运行参数"：串口、波特率、回放文件、两个显示阈值。
阈值只是显示参数（D6），不是研究结论。
"""

from __future__ import annotations

import configparser
import os
import sys
from pathlib import Path

DEFAULTS: dict[str, object] = {
    "serial_port": "",
    "baud": 115200,
    "replay": "",
    "warn_ppm": 1000,
    "alert_ppm": 2000,
    "aux_port": "",
}

INT_KEYS = ("baud", "warn_ppm", "alert_ppm")
STR_KEYS = ("serial_port", "replay", "aux_port")

BAUD_RANGE = (1200, 921600)
PPM_RANGE = (400, 5000)


def app_dir() -> Path:
    """打包后是 exe 所在目录；开发态是仓库根目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def config_path() -> Path:
    override = os.environ.get("VENT_CONFIG")
    return Path(override) if override else app_dir() / "config.ini"


def logs_dir() -> Path:
    override = os.environ.get("VENT_LOGS")
    return Path(override) if override else app_dir() / "logs"


def _read_ini(path: Path) -> configparser.ConfigParser | None:
    parser = configparser.ConfigParser()
    try:
        parser.read(path, encoding="utf-8")
    except (OSError, configparser.Error):
        return None
    return parser if parser.has_section("app") else None


def load_settings(path: str | Path | None = None) -> dict:
    """读配置；文件缺失或字段坏了都不抛异常，回落到默认值。"""
    target = Path(path) if path is not None else config_path()
    values = dict(DEFAULTS)
    parser = _read_ini(target)
    if parser is None:
        return values

    for key, default in DEFAULTS.items():
        if not parser.has_option("app", key):
            continue
        raw = parser.get("app", key).strip()
        if key in INT_KEYS:
            try:
                values[key] = int(raw)
            except ValueError:
                values[key] = default
        else:
            values[key] = raw
    return _sanitize(values)


def _sanitize(values: dict) -> dict:
    result = dict(DEFAULTS)
    result.update({key: values[key] for key in DEFAULTS if key in values})
    for key in STR_KEYS:
        result[key] = str(result[key]).strip()

    try:
        baud = int(result["baud"])
    except (TypeError, ValueError):
        baud = int(DEFAULTS["baud"])
    if not BAUD_RANGE[0] <= baud <= BAUD_RANGE[1]:
        baud = int(DEFAULTS["baud"])
    result["baud"] = baud

    try:
        warn = int(result["warn_ppm"])
        alert = int(result["alert_ppm"])
    except (TypeError, ValueError):
        warn, alert = int(DEFAULTS["warn_ppm"]), int(DEFAULTS["alert_ppm"])
    if not PPM_RANGE[0] <= warn < alert <= PPM_RANGE[1]:
        warn, alert = int(DEFAULTS["warn_ppm"]), int(DEFAULTS["alert_ppm"])
    result["warn_ppm"], result["alert_ppm"] = warn, alert
    return result


def validate_settings(values: dict, *, base: dict | None = None) -> dict:
    """保存前的严格校验；不合法就抛 ``ValueError``，由调用方转成 400。"""
    if not isinstance(values, dict):
        raise ValueError("设置必须是对象")

    merged = dict(DEFAULTS)
    if base:
        merged.update({key: base[key] for key in DEFAULTS if key in base})
    merged.update({key: values[key] for key in DEFAULTS if key in values})

    for key in STR_KEYS:
        raw = merged[key]
        if not isinstance(raw, str):
            raise ValueError(f"{key} 必须是字符串")
        merged[key] = raw.strip()

    for key in INT_KEYS:
        raw = merged[key]
        if isinstance(raw, bool):
            raise ValueError(f"{key} 必须是整数")
        try:
            number = int(raw)
        except (TypeError, ValueError):
            raise ValueError(f"{key} 必须是整数") from None
        if isinstance(raw, float) and not raw.is_integer():
            raise ValueError(f"{key} 必须是整数")
        merged[key] = number

    warn, alert = int(merged["warn_ppm"]), int(merged["alert_ppm"])
    if not PPM_RANGE[0] <= warn < alert <= PPM_RANGE[1]:
        raise ValueError("阈值需满足 400 ≤ 提醒 < 告警 ≤ 5000")

    baud = int(merged["baud"])
    if not BAUD_RANGE[0] <= baud <= BAUD_RANGE[1]:
        raise ValueError("波特率需在 1200–921600 之间")
    return merged


def save_settings(values: dict, path: str | Path | None = None) -> Path:
    """校验后整体写盘；先写临时文件再替换，避免写一半留下坏配置。"""
    clean = validate_settings(values)
    target = Path(path) if path is not None else config_path()
    target.parent.mkdir(parents=True, exist_ok=True)

    parser = configparser.ConfigParser()
    parser["app"] = {key: str(clean[key]) for key in DEFAULTS}
    temporary = target.with_name(target.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        parser.write(handle)
    temporary.replace(target)
    return target
