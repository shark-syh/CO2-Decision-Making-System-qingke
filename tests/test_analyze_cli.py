"""分析命令行的测试：JSON 结构、逐字节可复现、目录模式、退出码。"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from tools.analyze import main

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def run_json(capsys, *argv: str) -> tuple[dict, str]:
    code = main(["--json", *argv])
    captured = capsys.readouterr().out
    return json.loads(captured), captured


def test_json_report_shape(capsys) -> None:
    report, _ = run_json(
        capsys,
        "--in",
        str(FIXTURES / "good_2h.csv"),
        "--schedule",
        "sim",
    )

    assert report["schema"] == "vent.analysis/1"
    assert report["file"] == "good_2h.csv"
    assert report["source"]["simulated"] is True
    assert report["source"]["is_measured"] is False
    assert report["data"]["rows"] == 120
    assert report["protocol"]["passed"] is True
    assert [item["name"] for item in report["strategies"]] == ["B1", "B2", "P"]
    assert report["dose"]["observed"]["ppm_h"] > 0
    assert report["prediction"]["evaluation"]["n_events"] >= 1
    assert len(report["prediction"]["sensitivity"]) == 2


def test_report_is_byte_identical_across_runs(capsys) -> None:
    _, first = run_json(capsys, "--in", str(FIXTURES / "good_24h.csv"), "--schedule", "sim")
    _, second = run_json(capsys, "--in", str(FIXTURES / "good_24h.csv"), "--schedule", "sim")

    assert first == second
    # 不许出现 NaN / Infinity，否则报告里会出现 "NaN 分钟" 这种句子
    assert "NaN" not in first and "Infinity" not in first


def test_honesty_flags_are_present(capsys) -> None:
    report, _ = run_json(capsys, "--in", str(FIXTURES / "good_24h.csv"), "--schedule", "sim")
    joined = " ".join(report["notes"])

    assert "非实测" in joined
    assert "推演" in joined


def test_directory_mode_writes_index(tmp_path, capsys) -> None:
    target = tmp_path / "in"
    target.mkdir()
    for name in ("good_2h.csv", "good_24h.csv"):
        (target / name).write_bytes((FIXTURES / name).read_bytes())

    out = tmp_path / "out"
    code = main(["--in", str(target), "--out", str(out), "--schedule", "sim", "--quiet"])

    assert code == 0
    assert (out / "good_2h.json").exists()
    assert (out / "good_24h.json").exists()
    index = json.loads((out / "index.json").read_text(encoding="utf-8"))
    assert index["totals"]["files"] == 2
    assert index["totals"]["rows"] == 120 + 1440


def test_protocol_errors_return_exit_code_one(tmp_path, capsys) -> None:
    out = tmp_path / "out"
    code = main(["--in", str(FIXTURES / "bad_co2_zero.csv"), "--out", str(out), "--no-replay"])
    assert code == 1
    report = json.loads((out / "bad_co2_zero.json").read_text(encoding="utf-8"))
    assert report["protocol"]["errors"] >= 1
    assert report["protocol"]["rules"]["R5"]["ERROR"] >= 1


def test_missing_source_returns_two(capsys) -> None:
    assert main(["--in", "no/such/path.csv"]) == 2


def test_no_timestamp_in_output_keeps_it_reproducible(capsys, tmp_path) -> None:
    out = tmp_path / "out"
    main(["--in", str(FIXTURES / "good_2h.csv"), "--out", str(out), "--schedule", "sim", "--quiet"])
    text = (out / "good_2h.json").read_text(encoding="utf-8")
    assert "generated_at" not in text
    assert str(datetime.now().year) in text  # 数据本身的时间戳仍在
