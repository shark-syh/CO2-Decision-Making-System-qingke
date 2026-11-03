"""exe 的 --check 入口：不弹窗、只写报告时的行为。"""

from __future__ import annotations

from pathlib import Path

from app.desktop import run_check

FIXTURES = Path(__file__).parent / "fixtures"


def _copy(name: str, target: Path) -> Path:
    target.write_bytes((FIXTURES / name).read_bytes())
    return target


def test_check_passes_and_writes_report(tmp_path: Path, capsys) -> None:
    target = _copy("good_2h.csv", tmp_path / "20261103.csv")
    assert run_check(target, quiet=True) == 0

    report = tmp_path / "check_report.txt"
    assert report.exists()
    text = report.read_text(encoding="utf-8")
    assert "PASS" in text
    assert "120" in text
    assert "报告已写入" in capsys.readouterr().out


def test_check_fails_on_zero_co2(tmp_path: Path) -> None:
    target = _copy("bad_co2_zero.csv", tmp_path / "20261103.csv")
    assert run_check(target, quiet=True) == 1
    assert "R5" in (tmp_path / "check_report.txt").read_text(encoding="utf-8")


def test_check_missing_file_returns_2(tmp_path: Path, capsys) -> None:
    assert run_check(tmp_path / "missing.csv", quiet=True) == 2
    assert "文件不存在" in capsys.readouterr().err
