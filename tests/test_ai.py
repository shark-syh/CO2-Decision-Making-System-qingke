"""AI 辅助层的测试：上下文压缩、数字核对、缓存、无 key 降级、CLI 退出码。

全部离线：模型调用用假 transport 顶替，不碰网络。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.ai.client import AIConfig, AIUnavailable, chat
from app.ai.context import allowed_numbers, build_context
from app.ai.prompts import build_messages, build_user_prompt
from app.ai.verify import extract_numbers, verify_text
from tools import ai as ai_cli
from tools import analyze as analyze_cli

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture(scope="module")
def report(tmp_path_factory) -> dict:
    out = tmp_path_factory.mktemp("ai-report")
    code = analyze_cli.main(["--in", str(FIXTURES / "good_2h.csv"), "--out", str(out),
                             "--schedule", "sim", "--quiet"])
    assert code == 0
    return json.loads((out / "good_2h.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ 上下文


def test_context_contains_key_facts(report: dict) -> None:
    context = build_context(report)

    assert "good_2h.csv" in context
    assert "非实测" in context
    assert "暴露剂量" in context
    assert "模型推演" in context
    assert "ppm·h" in context
    # 一段数据 120 条，应出现在"数据点"里
    assert "120" in context


def test_context_marks_measurement_status(report: dict) -> None:
    text = build_context(report)
    assert "只能用于方法验证" in text


def test_allowed_numbers_include_percent_and_rounding() -> None:
    allowed = allowed_numbers({"coverage": 0.996, "dose": 9173.438})

    assert 0.996 in allowed
    assert 99.6 in allowed
    assert 9173.438 in allowed
    assert 9173 in allowed


# ------------------------------------------------------------------ 数字核对


def test_verify_accepts_numbers_from_report(report: dict) -> None:
    dose = report["dose"]["observed"]["ppm_h"]
    text = (
        "剂量为 {dose:.1f} ppm·h，覆盖率 {coverage:.1%}。\n"
        "数据从 {first} 开始。".format(
            dose=dose,
            coverage=report["dose"]["observed"]["coverage"],
            first=report["data"]["first_ts"],
        )
    )
    result = verify_text(text, report)

    assert result.ok, result.summary()
    assert result.checked >= 2


def test_verify_rejects_invented_number(report: dict) -> None:
    result = verify_text("剂量从 9173.5 ppm·h 降到 8000.0 ppm·h。", report)

    assert not result.ok
    assert "8000.0" in result.unmatched


def test_verify_accepts_rounding_to_integer(report: dict) -> None:
    dose = report["dose"]["observed"]["ppm_h"]
    result = verify_text(f"剂量约 {dose:.0f} ppm·h。", report)
    assert result.ok


def test_verify_rejects_unknown_time(report: dict) -> None:
    result = verify_text("2026-12-25 当天没有数据。", report)
    assert not result.ok
    assert any("2026-12-25" in token for token in result.missing_time)


def test_verify_ignores_list_markers(report: dict) -> None:
    result = verify_text("1. 第一点\n2. 第二点\n（3）第三点", report)
    assert result.ok
    assert result.checked == 0


def test_verify_allow_whitelists_manual_numbers(report: dict) -> None:
    missing = max(allowed_numbers(report)) + 1.234
    text = f"按 {missing:g} 的时间开窗。"
    assert not verify_text(text, report).ok
    assert verify_text(text, report, allow={missing}).ok


def test_extract_numbers_keeps_order() -> None:
    assert extract_numbers("从 1.5 到 2，再到 -3") == [1.5, 2.0, -3.0]


# ------------------------------------------------------------------ 客户端


def test_chat_without_key_raises(tmp_path) -> None:
    with pytest.raises(AIUnavailable) as info:
        chat([{"role": "user", "content": "hi"}], AIConfig(api_key=None), cache_dir=tmp_path)
    assert "VENT_AI_KEY" in str(info.value)


def test_chat_parses_response(tmp_path, monkeypatch) -> None:
    calls: list[dict] = []

    def fake(url, headers, payload, timeout):
        calls.append({"url": url, "payload": payload, "headers": headers})
        return {
            "choices": [{"message": {"content": "好的"}}],
            "usage": {"total_tokens": 42},
        }

    result = chat(
        [{"role": "user", "content": "hi"}],
        AIConfig(api_key="sk-test"),
        transport=fake,
        cache_dir=tmp_path,
    )

    assert result.text == "好的"
    assert result.usage == {"total_tokens": 42}
    assert calls[0]["url"].endswith("/chat/completions")
    assert calls[0]["headers"]["Authorization"] == "Bearer sk-test"
    assert calls[0]["payload"]["model"] == AIConfig().model


def test_chat_uses_cache_on_second_call(tmp_path) -> None:
    counter = {"n": 0}

    def fake(url, headers, payload, timeout):
        counter["n"] += 1
        return {"choices": [{"message": {"content": "第一次"}}]}

    messages = [{"role": "user", "content": "hi"}]
    config = AIConfig(api_key="sk-test")

    first = chat(messages, config, transport=fake, cache_dir=tmp_path)
    second = chat(messages, config, transport=fake, cache_dir=tmp_path)

    assert first.cached is False
    assert second.cached is True
    assert second.text == first.text
    assert counter["n"] == 1


def test_chat_wraps_transport_errors(tmp_path) -> None:
    def boom(url, headers, payload, timeout):
        raise RuntimeError("网线被拔了")

    with pytest.raises(AIUnavailable) as info:
        chat([{"role": "user", "content": "hi"}], AIConfig(api_key="sk-test"),
             transport=boom, cache_dir=tmp_path)
    assert "网线" in str(info.value)


# ------------------------------------------------------------------ 提示词


def test_prompt_carries_honesty_rules() -> None:
    messages = build_messages(task="summary", context="【数据】\n- 剂量 1 ppm·h")
    system = messages[0]["content"]

    assert "只能使用【数据】里出现过的数字" in system
    assert "模型推演" in system
    assert "不替作者下研究结论" in system


def test_qa_requires_question() -> None:
    with pytest.raises(ValueError):
        build_user_prompt(task="qa", context="【数据】")


def test_unknown_task_rejected() -> None:
    with pytest.raises(ValueError):
        build_messages(task="poem", context="【数据】")


# ------------------------------------------------------------------ CLI


def write_report(tmp_path: Path, report: dict) -> Path:
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    return path


def test_cli_prompt_writes_file_without_network(tmp_path, report, capsys) -> None:
    target = tmp_path / "prompt.txt"
    code = ai_cli.main(["prompt", "--json", str(write_report(tmp_path, report)),
                        "--task", "summary", "--out", str(target)])

    assert code == 0
    text = target.read_text(encoding="utf-8")
    assert "### system" in text
    assert "【数据】" in text


def test_cli_run_without_key_falls_back_to_prompt(tmp_path, report, capsys, monkeypatch) -> None:
    monkeypatch.delenv("VENT_AI_KEY", raising=False)
    target = tmp_path / "out.md"
    code = ai_cli.main(["run", "--json", str(write_report(tmp_path, report)),
                        "--task", "summary", "--out", str(target)])

    assert code == 0
    assert "### system" in target.read_text(encoding="utf-8")


def test_cli_run_writes_disclosure_and_footer(tmp_path, report, monkeypatch) -> None:
    monkeypatch.setenv("VENT_AI_KEY", "sk-test")
    monkeypatch.setattr(
        "app.ai.client._post_json",
        lambda url, headers, payload, timeout: {
            "choices": [{"message": {"content": "剂量为 %s ppm·h。" % f"{report['dose']['observed']['ppm_h']:.1f}"}}]
        },
    )
    target = tmp_path / "out.md"
    code = ai_cli.main([
        "run", "--json", str(write_report(tmp_path, report)), "--task", "summary",
        "--out", str(target), "--cache-dir", str(tmp_path / "cache"),
    ])

    assert code == 0
    text = target.read_text(encoding="utf-8")
    assert "数字核对：通过" in text
    assert "AI 依据" in text
    assert "模型推演" in text  # 页脚的口径提醒
    assert "非实测" in text


def test_cli_fails_when_model_invents_a_number(tmp_path, report, monkeypatch) -> None:
    monkeypatch.setenv("VENT_AI_KEY", "sk-test")
    monkeypatch.setattr(
        "app.ai.client._post_json",
        lambda url, headers, payload, timeout: {
            "choices": [{"message": {"content": "剂量降低了 97.3% ，效果很好。"}}]
        },
    )
    target = tmp_path / "out.md"
    code = ai_cli.main([
        "run", "--json", str(write_report(tmp_path, report)), "--task", "summary",
        "--out", str(target), "--cache-dir", str(tmp_path / "cache"),
    ])

    assert code == 1
    assert "数字核对未通过" in target.read_text(encoding="utf-8")


def test_cli_check_command(tmp_path, report) -> None:
    good = tmp_path / "good.md"
    good.write_text(f"剂量 {report['dose']['observed']['ppm_h']:.1f} ppm·h。", encoding="utf-8")
    assert ai_cli.main(["check", "--json", str(write_report(tmp_path, report)), "--text", str(good)]) == 0

    bad = tmp_path / "bad.md"
    bad.write_text("剂量 12345.6 ppm·h。", encoding="utf-8")
    assert ai_cli.main(["check", "--json", str(write_report(tmp_path, report)), "--text", str(bad)]) == 1


def test_cli_missing_report_returns_two(tmp_path) -> None:
    assert ai_cli.main(["prompt", "--json", str(tmp_path / "nope.json")]) == 2
