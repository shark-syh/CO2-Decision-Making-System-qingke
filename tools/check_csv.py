#!/usr/bin/env python
"""把交接单 §3 变成可执行报告：校验一个装置写出的 CSV 文件。

用法::

    python tools/check_csv.py D:\\DATA\\20261103.CSV
    python tools/check_csv.py --json sample.csv      # stdout 只输出 JSON

退出码：0 = 无 ERROR；1 = 有 ERROR；2 = 用法或读取失败。

报告写到被校验文件同目录的 ``check_report.txt``；目录只读时退回当前目录。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # 允许 python tools/check_csv.py 直接运行
    sys.path.insert(0, str(ROOT))

from app.protocol import CheckResult, check_path, issues_by_rule  # noqa: E402


def _rule_order(rule: str) -> int:
    try:
        return int(rule[1:])
    except ValueError:
        return 999


def _fmt_ts(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S") if value else "—"


def render_report(result: CheckResult, *, now: datetime | None = None, limit: int = 10) -> str:
    """生成给人看的中文报告（纯函数，方便测试与 exe 复用）。"""
    generated = (now or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
    status = "PASS" if result.passed else "FAIL"

    lines = [
        "教室通风决策系统 · 数据文件校验报告",
        "=" * 54,
        f"文件    : {result.path}",
        f"生成    : {generated}",
        f"结论    : {status}（{len(result.errors)} ERROR / {len(result.warnings)} WARN）",
        "",
        "概览",
        f"  数据行 {result.data_lines}   有效样本 {result.samples}   坏行 {result.bad_lines}",
    ]

    if result.first_ts and result.last_ts:
        lines.append(
            f"  时间跨度 {_fmt_ts(result.first_ts)} → {_fmt_ts(result.last_ts)}"
            f"（{result.span_seconds:.0f} s）"
        )
    else:
        lines.append("  时间跨度 —（没有可解析的数据行）")

    expected = result.expected_rows
    coverage = result.coverage
    if coverage is None:
        lines.append(f"  期望条数 —   覆盖率 —（跨度 < 60 min）   断档 {result.gaps} 次")
    else:
        lines.append(
            f"  期望条数 {expected}   覆盖率 {coverage:.1%}   断档 {result.gaps} 次"
        )

    lines.append(
        f"  重启头 {result.boots}   空 CO₂ {result.empty_co2}   "
        f"CRLF {'是' if result.crlf else '否'} / BOM {'是' if result.bom else '否'}"
    )
    lines.extend(["", "问题（按规则）"])

    if not result.issues:
        lines.append("  无")
    else:
        grouped = issues_by_rule(result.issues)
        for rule in sorted(grouped, key=_rule_order):
            items = grouped[rule]
            errors = sum(issue.is_error for issue in items)
            warns = len(items) - errors
            lines.append(f"  [{rule}] {errors} ERROR / {warns} WARN")
            for issue in items[:limit]:
                location = f"第 {issue.line_no} 行 " if issue.line_no else ""
                lines.append(f"    - {location}{issue.message}")
                if issue.raw:
                    lines.append(f"      > {issue.raw}")
            if len(items) > limit:
                lines.append(f"    …… 另有 {len(items) - limit} 条，省略")

    lines.extend(
        [
            "",
            "规则说明：ERROR 必须修；WARN 记入调试日志后可接受。",
            "协议依据：docs/protocol-v1.0.md（R1–R12）。",
        ]
    )
    return "\n".join(lines) + "\n"


def write_report(result: CheckResult, text: str) -> Path | None:
    """写到被校验文件旁边，失败则退回当前目录；都失败返回 None。"""
    for target in (result.path.parent / "check_report.txt", Path.cwd() / "check_report.txt"):
        try:
            target.write_text(text, encoding="utf-8")
            return target
        except OSError:
            continue
    return None


def to_dict(result: CheckResult) -> dict:
    return {
        "path": str(result.path),
        "passed": result.passed,
        "samples": result.samples,
        "data_lines": result.data_lines,
        "bad_lines": result.bad_lines,
        "boots": result.boots,
        "empty_co2": result.empty_co2,
        "gaps": result.gaps,
        "span_seconds": result.span_seconds,
        "expected_rows": result.expected_rows,
        "coverage": result.coverage,
        "crlf": result.crlf,
        "bom": result.bom,
        "errors": len(result.errors),
        "warnings": len(result.warnings),
        "issues": [
            {
                "rule": issue.rule,
                "level": issue.level,
                "line": issue.line_no,
                "message": issue.message,
                "raw": issue.raw,
            }
            for issue in result.issues
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="按《数据接口协议 v1.0》校验装置导出的 CSV 文件",
    )
    parser.add_argument("path", help="要校验的 CSV 文件，例如 D:\\DATA\\20261103.CSV")
    parser.add_argument("--json", action="store_true", help="stdout 只输出 JSON")
    parser.add_argument("--no-file", action="store_true", help="不写 check_report.txt")
    args = parser.parse_args(argv)

    source = Path(args.path)
    if not source.is_file():
        print(f"文件不存在：{source}", file=sys.stderr)
        return 2

    try:
        result = check_path(source)
    except OSError as exc:
        print(f"读取失败：{exc}", file=sys.stderr)
        return 2

    text = render_report(result)
    written = None if args.no_file else write_report(result, text)

    if args.json:
        print(json.dumps(to_dict(result), ensure_ascii=False, indent=2))
        if written:
            print(f"报告已写入：{written}", file=sys.stderr)
    else:
        print(text, end="")
        if written:
            print(f"报告已写入：{written}")

    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
