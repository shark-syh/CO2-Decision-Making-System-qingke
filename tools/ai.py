#!/usr/bin/env python
"""AI 辅助（离线）：把分析结果讲成人话，或模拟答辩。**不参与计算、不进实时链路。**

用法::

    # 1) 只导出提示词，不联网（没有 key 也能用，方便先看会发什么）
    python tools/ai.py prompt --json out/good_24h.json --task summary --out out/prompt.txt

    # 2) 真的调用（需要先设 $env:VENT_AI_KEY）
    python tools/ai.py run --json out/good_24h.json --task summary --out out/good_24h.summary.md

    # 3) 问答
    python tools/ai.py run --json out/good_24h.json --task qa --ask "下午剂量为什么比上午高？"

    # 4) 答辩模拟（可附加方案要点）
    python tools/ai.py run --json out/good_24h.json --task defense --extra 方案要点.md

    # 5) 单独核对一段文字里的数字
    python tools/ai.py check --json out/good_24h.json --text out/good_24h.summary.md

退出码：0 成功（或仅导出提示词）；1 数字核对未通过；2 用法/读取/AI 不可用。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # 允许 python tools/ai.py 直接运行
    sys.path.insert(0, str(ROOT))

from app.ai import (  # noqa: E402
    AIConfig,
    AIUnavailable,
    TASKS,
    build_context,
    build_messages,
    chat,
    render_prompt,
    verify_text,
)

DISCLOSURE = (
    "> 本文由 AI 依据 `{json_path}` 中的分析结果整理，**数字经 `tools/ai.py check` 逐项核对**；"
    "结论、引用与建议由作者判断，AI 不替代研究判断。\n"
    "> 生成命令：`{command}`\n"
)


def _common_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--json", dest="report", type=Path, required=True,
                        help="tools/analyze.py 生成的 JSON")
    parser.add_argument("--task", choices=TASKS, default="summary",
                        help="summary=讲解，qa=问答，defense=答辩模拟")
    parser.add_argument("--ask", help="qa 任务的问题")
    parser.add_argument("--extra", type=Path, help="补充材料（如方案要点），拼进提示词")
    parser.add_argument("--cache-dir", type=Path, help="模型响应缓存目录（默认 .cache/ai）")
    parser.add_argument("--allow", help="额外允许的数字，逗号分隔（人工确认过的）")
    parser.add_argument("--quiet", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    common = _common_parser()
    parser = argparse.ArgumentParser(description="AI 辅助：把分析结果讲成人话 / 模拟答辩（离线，不进实时链路）")
    subparsers = parser.add_subparsers(dest="command", required=True)

    prompt_parser = subparsers.add_parser("prompt", parents=[common], help="只导出提示词，不联网")
    prompt_parser.add_argument("--out", type=Path, help="输出文件；不给则打印到 stdout")

    run_parser = subparsers.add_parser("run", parents=[common], help="调用模型并核对数字")
    run_parser.add_argument("--out", type=Path, help="输出文件；不给则打印到 stdout")
    run_parser.add_argument("--require-live", action="store_true",
                            help="没有 key 时直接失败（默认只导出提示词）")

    check_parser = subparsers.add_parser("check", parents=[common], help="核对一段文字里的数字")
    check_parser.add_argument("--text", type=Path, required=True, help="待核对的文件")

    args = parser.parse_args(argv)

    report = _load_report(args.report)
    if report is None:
        return 2

    extra_text = None
    if args.extra:
        if not args.extra.exists():
            print(f"读不到补充材料：{args.extra}", file=sys.stderr)
            return 2
        extra_text = args.extra.read_text(encoding="utf-8", errors="replace")

    try:
        messages = build_messages(
            task=args.task,
            context=build_context(report),
            question=args.ask,
            extra=extra_text,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if args.command == "prompt":
        _emit(render_prompt(messages), args.out)
        if not args.quiet:
            target = f"：{args.out}" if args.out else ""
            print(f"已导出提示词{target}（未联网）。", file=sys.stderr)
        return 0

    if args.command == "check":
        return _run_check(args, report)

    return _run_live(args, report, messages)


def _run_live(args, report: dict, messages) -> int:
    config = AIConfig.from_env()
    try:
        result = chat(messages, config, cache_dir=args.cache_dir)
    except AIUnavailable as exc:
        if args.require_live:
            print(f"AI 不可用：{exc}", file=sys.stderr)
            return 2
        _emit(render_prompt(messages), args.out)
        print(f"未调用模型（{exc}）。已改为导出提示词，可复制到任意对话窗口使用。", file=sys.stderr)
        return 0

    verify = verify_text(result.text, report, allow=_parse_allow(args.allow))
    body = _compose(result.text, report=report, verify=verify, args=args)
    _emit(body, args.out)

    if not args.quiet:
        cache_note = "（命中缓存）" if result.cached else ""
        print(f"完成{cache_note}：模型 {result.model}；{verify.summary()}", file=sys.stderr)
        if args.out:
            print(f"输出：{args.out}", file=sys.stderr)
    return 0 if verify.ok else 1


def _run_check(args, report: dict) -> int:
    if not args.text.exists():
        print(f"读不到待核对文件：{args.text}", file=sys.stderr)
        return 2
    text = args.text.read_text(encoding="utf-8", errors="replace")
    result = verify_text(text, report, allow=_parse_allow(args.allow))
    print(result.summary())
    for token in result.unmatched[:20]:
        print(f"  ! 数据里没有：{token}")
    for token in result.missing_time[:10]:
        print(f"  ! 数据里没有这个时间：{token}")
    return 0 if result.ok else 1


def _compose(text: str, *, report: dict, verify, args) -> str:
    header = DISCLOSURE.format(json_path=args.report, command=_command(args))
    if verify.ok:
        status = f"> 数字核对：通过（{verify.checked} 个数字全部可回溯）。\n"
    else:
        status = f"> ⚠ 数字核对未通过：{verify.summary()}\n"
    return f"{header}{status}\n{text}\n\n---\n\n{_footer(report)}"


def _footer(report: dict) -> str:
    lines = [
        "**口径提醒**（引用时请保留）：",
        "- 三策略 B1/B2/P 为同一房间模型上的**模型推演**，不是三组真实对照实验；",
        "- 等效温降为线性外推，只用于策略间比较。",
    ]
    if not report.get("source", {}).get("is_measured", True):
        lines.append("- 数据被判定为**非实测**，以上数字仅用于方法验证，不能当实测结果引用。")
    return "\n".join(lines)


def _load_report(path: Path) -> dict | None:
    if not path.exists():
        print(f"读不到分析结果：{path}", file=sys.stderr)
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"分析结果不是合法 JSON：{exc}", file=sys.stderr)
        return None


def _parse_allow(text: str | None) -> set[float]:
    if not text:
        return set()
    values: set[float] = set()
    for piece in text.replace("，", ",").split(","):
        piece = piece.strip()
        if piece:
            values.add(float(piece))
    return values


def _command(args) -> str:
    parts = ["python tools/ai.py", args.command, "--json", str(args.report), "--task", args.task]
    if args.ask:
        parts += ["--ask", f'"{args.ask}"']
    return " ".join(parts)


def _emit(text: str, out: Path | None) -> None:
    if out is None:
        sys.stdout.write(text if text.endswith("\n") else text + "\n")
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
