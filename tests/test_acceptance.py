"""P5 自动验收脚本本身。"""

from __future__ import annotations

from pathlib import Path

from tools.acceptance import main, render_report, run_checks


def test_auto_checks_all_pass_and_manual_are_skipped() -> None:
    results = run_checks()
    assert all(item.status != "FAIL" for item in results)
    assert sum(item.status == "PASS" for item in results) == 8
    assert sum(item.status == "SKIP" for item in results) == 4


def test_report_lists_the_four_manual_items() -> None:
    text = render_report(run_checks())
    assert "自动 PASS 8" in text
    assert "待人工 4" in text
    assert "单 exe 干净机" in text
    assert "浮层置顶/不夺焦" in text


def test_main_writes_record(tmp_path: Path) -> None:
    target = tmp_path / "acceptance.md"
    assert main(["--out", str(target)]) == 0
    text = target.read_text(encoding="utf-8")
    assert "验收记录" in text
    assert "PASS" in text
