"""P0 契约测试：样例文件自身必须符合 docs/protocol-v1.0.md。

这里不解析协议（那是 P1 的 test_protocol.py），只保证 12 个样例是"合格的考题"：
- 正例真的干净、条数对、能重构出完整一天；
- 每个反例真的只带一个预期缺陷，并且声明了规则号；
- CRLF / BOM 这类字节级缺陷真的写进了文件。

生成方式：python tests/fixtures/build_fixtures.py
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
FILES = sorted(FIXTURES.glob("*.csv"))

GOOD = [p.name for p in FILES if p.name.startswith("good_")]
BAD = [p.name for p in FILES if not p.name.startswith("good_")]

TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
TEMP_RE = re.compile(r"^-?\d+\.\d$")
RH_RE = re.compile(r"^\d+\.\d$")
DATED_RE = re.compile(r"^(\d{8})(?:[._-].*)?\.csv$", re.IGNORECASE)


def raw_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def text(name: str) -> str:
    body = raw_bytes(name)
    if body.startswith(b"\xef\xbb\xbf"):
        body = body[3:]
    return body.decode("utf-8")


def lines(name: str) -> list[str]:
    return text(name).replace("\r\n", "\n").split("\n")


def data_rows(name: str) -> list[str]:
    return [line for line in lines(name) if line and not line.startswith("#")]


def declared_rule(name: str) -> str | None:
    match = re.search(r"^# expect=(R\d+)\s*$", text(name), re.MULTILINE)
    return match.group(1) if match else None


def test_exactly_twelve_fixtures() -> None:
    assert len(FILES) == 12, [p.name for p in FILES]
    assert len(GOOD) == 2
    assert len(BAD) == 10


@pytest.mark.parametrize("name", [p.name for p in FILES])
def test_fixture_ends_with_newline(name: str) -> None:
    assert raw_bytes(name).endswith(b"\n"), f"{name} 末行没有换行，解析器会丢最后一条"


def test_good_data_row_counts() -> None:
    assert len(data_rows("good_2h.csv")) == 120
    assert len(data_rows("good_24h.csv")) == 1440


@pytest.mark.parametrize("name", GOOD)
def test_good_rows_are_well_formed(name: str) -> None:
    for index, row in enumerate(data_rows(name), start=1):
        fields = row.split(",")
        assert len(fields) == 5, f"{name} 第 {index} 条字段数={len(fields)}: {row}"

        ts, co2, temp, rh, seq = fields
        assert TS_RE.match(ts), f"{name} 第 {index} 条时间戳: {ts}"
        datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")

        assert co2 == "" or (co2.isdigit() and 400 <= int(co2) <= 5000), f"{name} 第 {index} 条 CO2={co2!r}"
        assert co2 != "0", f"{name} 第 {index} 条把失败写成了 0"

        assert TEMP_RE.match(temp), f"{name} 第 {index} 条温度={temp!r}"
        assert RH_RE.match(rh), f"{name} 第 {index} 条湿度={rh!r}"
        assert seq.isdigit() and int(seq) == index, f"{name} 第 {index} 条 seq={seq!r}"


@pytest.mark.parametrize("name", GOOD)
def test_good_interval_is_60s(name: str) -> None:
    stamps = [datetime.strptime(row.split(",")[0], "%Y-%m-%d %H:%M:%S") for row in data_rows(name)]
    deltas = {(b - a).total_seconds() for a, b in zip(stamps, stamps[1:])}
    assert deltas == {60.0}, f"{name} 间隔不全是 60 s: {sorted(deltas)}"


def test_good_2h_has_one_boot_and_three_debug_lines() -> None:
    debug = [line for line in lines("good_2h.csv") if line.startswith("#")]
    assert len([line for line in debug if line.startswith("# fw=")]) == 1
    assert len([line for line in debug if not line.startswith("# fw=")]) == 3


def test_good_24h_has_two_boots_and_three_empty_co2() -> None:
    debug = [line for line in lines("good_24h.csv") if line.startswith("#")]
    assert len([line for line in debug if line.startswith("# fw=")]) == 2

    empty = [row for row in data_rows("good_24h.csv") if row.split(",")[1] == ""]
    assert len(empty) == 3


def test_good_24h_seq_continues_across_restart() -> None:
    rows = lines("good_24h.csv")
    restart = next(i for i, line in enumerate(rows) if "boot=2026-11-03 12:30:58" in line)

    before = [r for r in rows[:restart] if r and not r.startswith("#")]
    after = [r for r in rows[restart:] if r and not r.startswith("#")]

    assert int(before[-1].split(",")[4]) == 751
    assert int(after[0].split(",")[4]) == 752


@pytest.mark.parametrize("name", GOOD)
def test_good_files_declare_no_expected_rule(name: str) -> None:
    assert declared_rule(name) is None


def test_bad_files_all_declare_a_rule() -> None:
    declared = {declared_rule(name) for name in BAD}
    assert declared == {"R1", "R2", "R3", "R4", "R5", "R8", "R9", "R10", "R11"}, declared


@pytest.mark.parametrize("name", BAD)
def test_bad_files_explain_themselves(name: str) -> None:
    assert re.search(r"^# note=.+", text(name), re.MULTILINE), f"{name} 缺少 # note="


@pytest.mark.parametrize("name", BAD)
def test_bad_files_have_no_column_header(name: str) -> None:
    assert not any(line.startswith("ts,co2_ppm") for line in lines(name))


def test_bad_crlf_really_uses_crlf() -> None:
    assert b"\r\n" in raw_bytes("bad_crlf.csv")
    assert raw_bytes("bad_crlf.csv").count(b"\n") == raw_bytes("bad_crlf.csv").count(b"\r\n")


def test_bad_bom_really_starts_with_bom() -> None:
    assert raw_bytes("bad_bom.csv").startswith(b"\xef\xbb\xbf")


def test_dated_fixture_matches_filename_rule() -> None:
    match = DATED_RE.match("20261103_bad_ts_date.csv")
    assert match is not None
    assert match.group(1) == "20261103"

    rows = [row.split(",")[0] for row in data_rows("20261103_bad_ts_date.csv")]
    assert {ts[:10] for ts in rows} == {"2026-11-02"}, "R3 样例的行内日期必须与文件名不同"


def test_bad_co2_zero_really_has_zero() -> None:
    assert any(row.split(",")[1] == "0" for row in data_rows("bad_co2_zero.csv"))


def test_bad_field_count_really_has_wrong_counts() -> None:
    counts = {len(row.split(",")) for row in data_rows("bad_field_count.csv")}
    assert 5 in counts and (4 in counts or 6 in counts)


def test_bad_interval_really_has_a_gap() -> None:
    stamps = [datetime.strptime(row.split(",")[0], "%Y-%m-%d %H:%M:%S") for row in data_rows("bad_interval.csv")]
    gaps = [(b - a).total_seconds() for a, b in zip(stamps, stamps[1:])]
    assert max(gaps) >= 300
