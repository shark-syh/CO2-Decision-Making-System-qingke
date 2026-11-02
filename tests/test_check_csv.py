"""校验器 CLI 与报告测试：B 拿到的那份 check_report.txt 不能出错。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from app.protocol import check_path
from tools.check_csv import main, render_report, to_dict

FIXTURES = Path(__file__).parent / "fixtures"


def copy_fixture(name: str, tmp_path: Path) -> Path:
    target = tmp_path / name
    shutil.copy2(FIXTURES / name, target)
    return target


def test_good_report_reads_like_a_pass() -> None:
    result = check_path(FIXTURES / "good_2h.csv")
    text = render_report(result)
    assert "PASS（0 ERROR / 0 WARN）" in text
    assert "覆盖率 100.0%" in text
    assert "问题（按规则）\n  无" in text


def test_bad_report_points_at_the_line() -> None:
    result = check_path(FIXTURES / "bad_co2_zero.csv")
    text = render_report(result)
    assert "FAIL" in text
    assert "[R5]" in text
    assert "第 5 行" in text
    assert "0，疑似把读失败写成了 0" in text


def test_main_returns_zero_and_writes_report(tmp_path: Path) -> None:
    target = copy_fixture("good_2h.csv", tmp_path)
    assert main([str(target)]) == 0

    report = tmp_path / "check_report.txt"
    assert report.exists()
    assert "PASS" in report.read_text(encoding="utf-8")


def test_main_returns_one_for_error(tmp_path: Path) -> None:
    target = copy_fixture("bad_co2_zero.csv", tmp_path)
    assert main([str(target)]) == 1

    report = (tmp_path / "check_report.txt").read_text(encoding="utf-8")
    assert "FAIL" in report


def test_main_missing_file_returns_two(tmp_path: Path) -> None:
    assert main([str(tmp_path / "nope.csv")]) == 2


def test_json_mode_prints_pure_json(tmp_path: Path, capsys) -> None:
    target = copy_fixture("bad_co2_zero.csv", tmp_path)
    assert main([str(target), "--json"]) == 1

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["passed"] is False
    assert payload["errors"] >= 1
    assert any(issue["rule"] == "R5" for issue in payload["issues"])
    assert "报告已写入" in captured.err


def test_no_file_skips_report(tmp_path: Path) -> None:
    target = copy_fixture("good_2h.csv", tmp_path)
    assert main([str(target), "--no-file"]) == 0
    assert not (tmp_path / "check_report.txt").exists()


def test_empty_file_is_a_failure(tmp_path: Path, capsys) -> None:
    target = tmp_path / "20261103.csv"
    target.write_bytes(b"")

    result = check_path(target)
    assert not result.passed
    assert any(issue.rule == "R12" for issue in result.issues)

    assert main([str(target)]) == 1
    assert "没有任何数据行" in capsys.readouterr().out


def test_to_dict_is_json_serialisable() -> None:
    payload = to_dict(check_path(FIXTURES / "good_24h.csv"))
    json.dumps(payload, ensure_ascii=False)
    assert payload["samples"] == 1440
    assert payload["boots"] == 2
    assert payload["errors"] == 0
