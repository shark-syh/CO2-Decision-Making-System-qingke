"""P1 契约测试：解析器与校验规则必须逐条对上 docs/protocol-v1.0.md。"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.protocol import (
    ERROR,
    WARN,
    Issue,
    Sample,
    StreamChecker,
    check_path,
    date_from_filename,
    error_code,
    parse_line,
)

FIXTURES = Path(__file__).parent / "fixtures"


def rules(result) -> set[str]:
    return {issue.rule for issue in result.issues}


def row(ts: str = "2026-11-03 08:15:00", co2: str = "612", temp: str = "21.4", rh: str = "48.2", seq: str = "1") -> str:
    return f"{ts},{co2},{temp},{rh},{seq}"


# ---------------------------------------------------------------- 单行解析


def test_parse_normal_row() -> None:
    parsed = parse_line(row())
    assert parsed.kind == "data"
    assert parsed.issues == []
    assert parsed.sample is not None
    assert parsed.sample.ts == datetime(2026, 11, 3, 8, 15, 0)
    assert parsed.sample.co2_ppm == 612
    assert parsed.sample.temp_c == 21.4
    assert parsed.sample.rh_pct == 48.2
    assert parsed.sample.seq == 1


def test_empty_fields_become_none_not_zero() -> None:
    parsed = parse_line(row(co2="", temp="", rh=""))
    assert parsed.sample is not None
    assert parsed.sample.co2_ppm is None
    assert parsed.sample.temp_c is None
    assert parsed.sample.rh_pct is None
    assert not parsed.has_error, "空值是合法状态，不应报错"


def test_zero_is_an_error_and_not_kept() -> None:
    parsed = parse_line(row(co2="0"))
    assert parsed.sample is not None
    assert parsed.sample.co2_ppm is None, "0 绝不能被当成读数传下去"
    assert any(issue.rule == "R5" and issue.is_error for issue in parsed.issues)


@pytest.mark.parametrize(
    ("line", "rule"),
    [
        (row() + ",extra", "R1"),
        ("2026-11-03 08:15:00,612,21.4,48.2", "R1"),
        ("2026/11/03 08:15:00,612,21.4,48.2,1", "R2"),
        ("2026-11-03 25:16:00,612,21.4,48.2,1", "R2"),
        ("2026-02-30 08:15:00,612,21.4,48.2,1", "R2"),
        (row(co2="612.0"), "R5"),
        (row(co2="399"), "R5"),
        (row(co2="5001"), "R5"),
        (row(co2="abc"), "R5"),
        (row(temp="21"), "R6"),
        (row(rh="48.20"), "R7"),
        (row(seq="0"), "R8"),
        (row(seq="x"), "R8"),
    ],
)
def test_invalid_fields_report_expected_rule(line: str, rule: str) -> None:
    parsed = parse_line(line)
    assert parsed.has_error
    assert rule in {issue.rule for issue in parsed.issues}


def test_out_of_range_temperature_is_only_a_warning() -> None:
    parsed = parse_line(row(temp="60.0"))
    assert parsed.sample is not None, "越界只记 WARN，样本仍然保留"
    assert any(issue.rule == "R6" and issue.level == WARN for issue in parsed.issues)
    assert not parsed.has_error


def test_bad_timestamp_drops_sample() -> None:
    parsed = parse_line("2026/11/03 08:15:00,612,21.4,48.2,1")
    assert parsed.sample is None
    assert parsed.kind == "data"


def test_quotes_and_chinese_are_rejected() -> None:
    quoted = parse_line('"2026-11-03 08:15:00",612,21.4,48.2,1')
    assert any(issue.rule == "R10" and issue.is_error for issue in quoted.issues)

    chinese = parse_line(row(seq="1 教室"))
    assert any(issue.rule == "R10" and issue.is_error for issue in chinese.issues)


def test_space_in_field_is_warning() -> None:
    parsed = parse_line(row(temp=" 21.4"))
    assert any(issue.rule == "R10" and issue.level == WARN for issue in parsed.issues)


def test_bom_is_stripped_with_warning() -> None:
    parsed = parse_line("\ufeff" + row())
    assert parsed.sample is not None
    assert parsed.raw.startswith("2026-11-03")
    assert any(issue.rule == "R10" and issue.level == WARN for issue in parsed.issues)


def test_comment_blank_and_boot() -> None:
    boot = parse_line("# fw=v0.1,boot=2026-11-03 07:58:12,dev=ESP32-S3-N16R8")
    assert boot.kind == "comment"
    assert boot.is_boot
    assert boot.sample is None

    err = parse_line("# ERR code=SD_INIT")
    assert err.kind == "comment"
    assert not err.is_boot

    assert parse_line("").kind == "blank"
    assert parse_line("   ").kind == "blank"
    assert parse_line("\r\n").kind == "blank"


def test_crlf_is_tolerated_but_not_flagged_here() -> None:
    parsed = parse_line(row() + "\r\n")
    assert parsed.sample is not None
    assert not parsed.issues, "R9 是文件级规则，由 check_path 报一次"


def test_formatted_round_trip() -> None:
    original = row(co2="", temp="21.4", rh="48.2", seq="7")
    parsed = parse_line(original)
    assert parsed.sample is not None
    assert parsed.sample.formatted() == original


def test_date_from_filename() -> None:
    assert str(date_from_filename("20261103.CSV")) == "2026-11-03"
    assert str(date_from_filename("20261103_bad_ts_date.csv")) == "2026-11-03"
    assert date_from_filename("good_2h.csv") is None
    assert date_from_filename("20261399.csv") is None


def test_error_code_from_comment() -> None:
    assert error_code("# ERR code=SD_INIT") == "SD_INIT"
    assert error_code("# ERR code=CO2_TIMEOUT\n") == "CO2_TIMEOUT"
    assert error_code("# ERR code=bad code") is None
    assert error_code("# fw=v0.1,boot=2026-11-03 07:58:12,dev=ESP32-S3-N16R8") is None
    assert error_code("# SD OK, I2C: 0x44 0x68") is None


# ---------------------------------------------------------------- 上下文规则


def test_duplicate_timestamp_is_r4() -> None:
    checker = StreamChecker()
    checker.feed_line(row(seq="1"), 1)
    checker.feed_line(row(seq="2"), 2)
    assert {issue.rule for issue in checker.issues} == {"R4"}


def test_seq_must_start_at_one() -> None:
    checker = StreamChecker()
    checker.feed_line(row(seq="5"), 1)
    assert any(issue.rule == "R8" for issue in checker.issues)


def test_seq_gap_is_r8() -> None:
    checker = StreamChecker()
    for index, seq in enumerate([1, 2, 4], start=1):
        checker.feed_line(row(ts=f"2026-11-03 08:{index:02d}:00", seq=str(seq)), index)
    assert any(issue.rule == "R8" for issue in checker.issues)


def test_interval_gap_is_r11_and_counts() -> None:
    checker = StreamChecker()
    checker.feed_line(row(ts="2026-11-03 08:00:00", seq="1"), 1)
    checker.feed_line(row(ts="2026-11-03 08:07:00", seq="2"), 2)
    assert any(issue.rule == "R11" for issue in checker.issues)
    assert checker.gaps == 1


def test_r12_coverage_error_on_sparse_file() -> None:
    checker = StreamChecker("20261103.csv")
    start = datetime(2026, 11, 3, 8, 0, 0)
    for index in range(13):
        ts = start + timedelta(minutes=10 * index)
        checker.feed_line(f"{ts:%Y-%m-%d %H:%M:%S},600,21.0,45.0,{index + 1}", index + 1)
    checker.finish()
    assert any(issue.rule == "R12" and issue.level == ERROR for issue in checker.issues)


def test_r12_skipped_for_short_span() -> None:
    checker = StreamChecker()
    checker.feed_line(row(ts="2026-11-03 08:00:00", seq="1"), 1)
    checker.feed_line(row(ts="2026-11-03 08:01:00", seq="2"), 2)
    checker.finish()
    assert not any(issue.rule == "R12" for issue in checker.issues)


def test_issue_dataclass_is_error() -> None:
    assert Issue("R1", ERROR, "").is_error
    assert not Issue("R9", WARN, "").is_error


# ---------------------------------------------------------------- 样例文件


def test_good_2h_has_no_errors() -> None:
    result = check_path(FIXTURES / "good_2h.csv")
    assert result.passed, [f"{i.rule} {i.message}" for i in result.errors]
    assert result.samples == 120
    assert result.boots == 1
    assert result.data_lines == 120
    assert result.coverage == pytest.approx(1.0)


def test_good_24h_has_no_errors_and_three_empty_co2() -> None:
    result = check_path(FIXTURES / "good_24h.csv")
    assert result.passed, [f"{i.rule} {i.message}" for i in result.errors]
    assert result.samples == 1440
    assert result.boots == 2
    assert result.empty_co2 == 3
    assert result.coverage == pytest.approx(1.0)


@pytest.mark.parametrize(
    ("filename", "rule", "level"),
    [
        ("bad_co2_zero.csv", "R5", ERROR),
        ("bad_field_count.csv", "R1", ERROR),
        ("bad_ts_format.csv", "R2", ERROR),
        ("20261103_bad_ts_date.csv", "R3", ERROR),
        ("bad_duplicate_ts.csv", "R4", ERROR),
        ("bad_seq_jump.csv", "R8", ERROR),
        ("bad_crlf.csv", "R9", WARN),
        ("bad_bom.csv", "R10", WARN),
        ("bad_chinese.csv", "R10", ERROR),
        ("bad_interval.csv", "R11", WARN),
    ],
)
def test_each_bad_fixture_hits_its_rule(filename: str, rule: str, level: str) -> None:
    result = check_path(FIXTURES / filename)
    hits = [issue for issue in result.issues if issue.rule == rule]
    assert hits, f"{filename} 没有命中 {rule}：{[i.rule for i in result.issues]}"
    assert any(issue.level == level for issue in hits)


def test_bom_and_crlf_are_flagged_once_at_file_level() -> None:
    bom = check_path(FIXTURES / "bad_bom.csv")
    assert bom.bom
    assert sum(issue.rule == "R10" for issue in bom.issues) >= 1

    crlf = check_path(FIXTURES / "bad_crlf.csv")
    assert crlf.crlf
    assert sum(issue.rule == "R9" for issue in crlf.issues) == 1


def test_sample_rejects_negative_zero() -> None:
    sample = Sample(ts=datetime(2026, 11, 3, 8, 0), seq=1, temp_c=-0.04)
    assert sample.formatted().split(",")[2] == "-0.0"
