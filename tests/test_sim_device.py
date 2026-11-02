"""模拟装置测试：它生成的假数据必须过得了真校验器，且必须自报"模拟"。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from app.protocol import check_path, error_code
from tools.sim_device import build_lines, main

START = datetime(2026, 11, 3, 0, 0, 0)


def data_lines(lines: list[str]) -> list[str]:
    return [line for line in lines if line and not line.startswith("#")]


def test_header_marks_itself_as_simulated() -> None:
    lines = list(build_lines(START, 5))
    assert lines[0].startswith("# fw=sim-"), "模拟数据的头行必须能被识别出来"
    assert any("非实测" in line for line in lines)


def test_rows_are_protocol_shaped_and_sequential() -> None:
    lines = data_lines(list(build_lines(START, 120)))
    assert len(lines) == 120
    assert lines[0].startswith("2026-11-03 00:00:00,")
    assert lines[-1].startswith("2026-11-03 01:59:00,")
    assert [line.split(",")[4] for line in lines] == [str(i) for i in range(1, 121)]


def test_written_file_passes_the_real_checker(tmp_path: Path) -> None:
    out = tmp_path / "SIM_20261103.csv"
    assert main(["--out", str(out), "--hours", "2", "--start", "2026-11-03 00:00:00"]) == 0

    result = check_path(out)
    assert result.passed, [f"{i.rule} {i.message}" for i in result.errors]
    assert result.samples == 120
    assert result.boots == 1


def test_empty_every_leaves_legal_gaps(tmp_path: Path) -> None:
    out = tmp_path / "SIM_20261103.csv"
    assert main(
        ["--out", str(out), "--hours", "1", "--empty-every", "10", "--start", "2026-11-03 00:00:00"]
    ) == 0

    result = check_path(out)
    assert result.passed
    assert result.empty_co2 == 5


def test_err_line_is_parseable() -> None:
    lines = list(build_lines(START, 10, err="SD_INIT"))
    errors = [line for line in lines if line.startswith("# ERR")]
    assert len(errors) == 1
    assert error_code(errors[0]) == "SD_INIT"


def test_short_run_still_has_all_fields() -> None:
    lines = data_lines(list(build_lines(START, 1)))
    assert len(lines) == 1
    assert len(lines[0].split(",")) == 5
