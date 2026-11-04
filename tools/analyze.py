#!/usr/bin/env python
"""离线分析：一份（或一目录的）CSV → 结构化 JSON。

用法::

    python tools/analyze.py --in tests/fixtures/good_24h.csv --out out --schedule sim
    python tools/analyze.py --in D:\\DATA --out out --n-person 45
    python tools/analyze.py --in tests/fixtures/good_24h.csv --json   # stdout 只有 JSON

它做的事，按顺序：

1. 用 :mod:`app.protocol` 校验文件（同一套 R1–R12），坏行不进分析；
2. 从曲线里自动找出"开窗通风"段（CO₂ 快速下降），剩下的连续段当"闭窗段"；
3. 闭窗段动态回归反推 Q，开窗段衰减回归反推 τ 与 Q_open；
4. 用标定出的参数把 B1/B2/P 三种策略各回放一遍（**模型推演，不是实测对照**）；
5. 算暴露剂量、TTC 预测的历史命中率、温度代价 α；
6. 输出 JSON（字段名稳定，报告与前端共用）。

退出码：0 成功；1 分析完成但协议有 ERROR；2 用法或读取失败。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # 允许 python tools/analyze.py 直接运行
    sys.path.insert(0, str(ROOT))

from app.analysis import (  # noqa: E402
    RoomParams,
    calibrate_alpha,
    dose,
    evaluate,
    fit_closed_dynamic,
    fit_decay,
    pareto_front,
    predict,
    replay_strategies,
)
from app.analysis.replay import default_specs  # noqa: E402
from app.analysis.thermal import (  # noqa: E402
    Span,
    build_events,
    find_decay_spans,
    median_drop_per_10min,
)
from app.dataset import is_simulated, list_csv_files, load_samples  # noqa: E402
from app.protocol import Sample, check_path  # noqa: E402

SCHEMA = "vent.analysis/1"
DEFAULT_ALPHA = 0.31


# ---------------------------------------------------------------- 区间切分


def closed_spans(
    samples: list[Sample],
    open_spans: list[Span],
    *,
    min_minutes: float = 20.0,
    max_gap_min: float = 10.0,
) -> list[Span]:
    """把"不在开窗段里"的样本切成连续闭窗段；断档超过 ``max_gap_min`` 就断开。"""
    result: list[Span] = []
    run_start: datetime | None = None
    last_ts: datetime | None = None

    for sample in samples:
        inside = any(span.start <= sample.ts < span.end for span in open_spans)
        if inside:
            if run_start is not None and last_ts is not None:
                result.append(Span(run_start, last_ts + timedelta(minutes=1)))
            run_start = None
            last_ts = None
            continue
        if run_start is None:
            run_start = sample.ts
        elif last_ts is not None and (sample.ts - last_ts).total_seconds() > max_gap_min * 60:
            result.append(Span(run_start, last_ts + timedelta(minutes=1)))
            run_start = sample.ts
        last_ts = sample.ts

    if run_start is not None and last_ts is not None:
        result.append(Span(run_start, last_ts + timedelta(minutes=1)))
    return [span for span in result if span.minutes >= min_minutes]


def samples_in(samples: list[Sample], span: Span) -> list[Sample]:
    return [sample for sample in samples if span.start <= sample.ts < span.end]


# ---------------------------------------------------------------- 工况与人数


def every_55_breaks() -> list[tuple[int, int]]:
    """B1 的默认课表：45 分钟上课 + 10 分钟课间（一天里的分钟区间）。"""
    return [(minute, minute + 10) for minute in range(45, 1440, 55)]


def sim_schedule():
    """样例数据用的课表（与 ``app.sim`` 完全一致，便于反演自检）。"""
    from app.sim import SCHEDULE

    def occupancy(ts: datetime) -> int:
        minute = ts.hour * 60 + ts.minute
        for start, end, people, _ in SCHEDULE:
            if start <= minute < end:
                return people
        return 0

    breaks = [(start, end) for start, end, _, window in SCHEDULE if window]
    return occupancy, breaks


def constant_occupancy(people: int):
    def occupancy(_: datetime) -> int:
        return people

    return occupancy


# ---------------------------------------------------------------- 单文件分析


def _median_ok(fits, *, low: float, high: float) -> float | None:
    values = [fit.q_m3_h for fit in fits if fit.q_m3_h is not None and low <= fit.q_m3_h <= high]
    return median(values) if values else None


def analyse_file(path: Path, args: argparse.Namespace) -> dict:
    samples = load_samples(path)
    check = check_path(path)
    simulated = is_simulated(path)

    decay_spans = find_decay_spans(samples)
    closed = closed_spans(samples, decay_spans)

    closed_fits = [fit_closed_dynamic(samples_in(samples, span), c_out=args.c_out) for span in closed]
    decay_fits = [fit_decay(samples_in(samples, span), c_out=args.c_out) for span in decay_spans]

    q_closed = _median_ok(closed_fits, low=20.0, high=5000.0)
    q_open = _median_ok(decay_fits, low=100.0, high=20000.0)

    events = []
    for index, span in enumerate(decay_spans):
        fit = decay_fits[index] if index < len(decay_fits) else None
        per_event = fit.q_m3_h if fit is not None and fit.q_m3_h and fit.q_m3_h > 0 else q_open
        events.extend(
            build_events(
                samples_in(samples, span),
                [span],
                q_m3_h=per_event,
                delta_t_out_k=args.delta_t_out,
            )
        )
    alpha_fit = calibrate_alpha(events, volume=args.room_v)

    c_th = float(args.c_th)
    observed = dose(samples, c_th=c_th)
    prediction_eval = evaluate(
        samples,
        c_th=c_th,
        window_min=args.window,
        lead_horizon_min=args.lead,
    )
    short_window = max(3.0, args.window / 2.0)
    sensitivity = []
    for window in sorted({args.window, short_window}):
        result = evaluate(samples, c_th=c_th, window_min=window, lead_horizon_min=args.lead)
        sensitivity.append({
            "window_min": window,
            "hit_rate": result.hit_rate,
            "lead_time_min": result.lead_time_min,
            "mae_min": result.mae_min,
        })
    snapshot = predict(samples, c_th=c_th, window_min=args.window)

    params = RoomParams(
        volume_m3=args.room_v,
        c_out_ppm=args.c_out,
        g_m3_h_person=args.g,
        q_closed_m3_h=q_closed or 200.0,
        q_open_m3_h=q_open or 1500.0,
        alpha=(args.alpha if args.alpha is not None else (alpha_fit.alpha or DEFAULT_ALPHA)),
        delta_t_out_k=args.delta_t_out,
    )

    strategies: list[dict] = []
    pareto: list[str] = []
    occupancy_note = ""
    if args.no_replay or len(samples) < 2:
        occupancy_note = "样本不足或 --no-replay，跳过策略回放"
    else:
        if args.schedule == "sim":
            occupancy, breaks = sim_schedule()
            occupancy_note = "课表与人数取自 app.sim.SCHEDULE（样例反演）"
        else:
            occupancy = constant_occupancy(int(args.n_person))
            breaks = every_55_breaks()
            occupancy_note = (
                f"恒定 {int(args.n_person)} 人；B1 课表按“45 分钟上课 + 10 分钟课间”假设生成"
            )
        results = replay_strategies(
            samples,
            occupancy=occupancy,
            c_th=c_th,
            params=params,
            specs=default_specs(breaks),
            window_min=max(3.0, args.window / 2.0),
        )
        strategies = [result.as_dict() for result in results]
        pareto = pareto_front(results)

    notes: list[str] = []
    warnings: list[str] = []
    if simulated:
        notes.append(
            "数据判定为非实测（样例/回放/SIM_ 前缀/无 fw 头）。以下数字只用于方法验证，"
            "不能当实测结果写进报告；界面上也必须保留“非实测”水印。"
        )
    if strategies:
        notes.append(
            "B1/B2/P 是同一房间模型上的推演，不是三组真实对照实验；实测能提供的只有“实际发生了什么”。"
            "策略里的等效温降按 α × 理论温降线性外推，没有计人体与日照复热，只用于策略间比较；"
            "单次开窗的温降见 thermal.events。"
        )
    if occupancy_note:
        notes.append(occupancy_note)
    if alpha_fit.alpha is None:
        warnings.append(f"α 未标定：{alpha_fit.note}；回放暂用默认 {DEFAULT_ALPHA}")
    if q_closed is None:
        warnings.append("闭窗段反推 Q 失败：没有满足条件的闭窗稳定段，回放用默认 200 m³/h")
    if q_open is None:
        warnings.append("开窗段反推 τ 失败：没有检测到足够长的开窗衰减段，回放用默认 1500 m³/h")
    if check.errors:
        warnings.append(f"协议校验有 {len(check.errors)} 条 ERROR，坏行已排除在分析之外")
    if not decay_spans:
        warnings.append("没有检测到开窗衰减段；温度代价与 Q_open 都无从谈起")

    return {
        "schema": SCHEMA,
        "file": path.name,
        "source": {
            "kind": "csv",
            "simulated": simulated,
            "is_measured": not simulated,
        },
        "room": params.as_dict(),
        "data": {
            "rows": len(samples),
            "co2_valid": sum(1 for sample in samples if sample.co2_ppm is not None),
            "empty_co2": check.empty_co2,
            "bad_lines": check.bad_lines,
            "first_ts": _fmt(check.first_ts),
            "last_ts": _fmt(check.last_ts),
            "span_hours": round(check.span_seconds / 3600.0, 3),
        },
        "protocol": {
            "passed": check.passed,
            "errors": len(check.errors),
            "warnings": len(check.warnings),
            "rules": _rule_counts(check),
        },
        "sessions": {
            "closed": [fit.as_dict() for fit in closed_fits],
            "decay": [fit.as_dict() for fit in decay_fits],
            "n_decay_events": len(decay_spans),
        },
        "prediction": {
            "c_th_ppm": c_th,
            "window_min": args.window,
            "snapshot": snapshot.as_dict(),
            "evaluation": prediction_eval.as_dict(),
            "sensitivity": sensitivity,
        },
        "dose": {
            "c_th_ppm": c_th,
            "observed": observed.as_dict(),
            "strategies": {
                item["name"]: round(item["dose_ppm_h"], 3) for item in strategies
            },
        },
        "strategies": strategies,
        "pareto": pareto,
        "thermal": {
            "delta_t_out_k": args.delta_t_out,
            "events": [event.as_dict(args.room_v) for event in events],
            "n_events": len(events),
            "drop_per_10min_c": median_drop_per_10min(events),
            "equiv_drop_rate_c_per_h": round(
                params.alpha * params.q_open_m3_h * params.delta_t_out_k / params.volume_m3, 3
            ),
            "alpha": alpha_fit.as_dict(),
        },
        "notes": notes,
        "warnings": warnings,
    }


def _fmt(value: datetime | None) -> str | None:
    return value.strftime("%Y-%m-%d %H:%M:%S") if value else None


def _rule_counts(check) -> dict[str, dict[str, int]]:
    counts: dict[str, dict[str, int]] = {}
    for issue in check.issues:
        bucket = counts.setdefault(issue.rule, {"ERROR": 0, "WARN": 0})
        bucket["ERROR" if issue.is_error else "WARN"] += 1
    return counts


# ---------------------------------------------------------------- 输出


def _round_floats(value, digits: int = 3):
    if isinstance(value, float):
        return round(value, digits)
    if isinstance(value, dict):
        return {key: _round_floats(item, digits) for key, item in value.items()}
    if isinstance(value, list):
        return [_round_floats(item, digits) for item in value]
    return value


def dump_json(payload: dict) -> str:
    """稳定的 JSON 文本：键排序、缩进固定、NaN/Infinity 直接报错。"""
    return json.dumps(
        _round_floats(payload),
        ensure_ascii=False,
        sort_keys=True,
        indent=2,
        allow_nan=False,
    ) + "\n"


def summary_lines(report: dict) -> list[str]:
    name = report["file"]
    data = report["data"]
    protocol = report["protocol"]
    sessions = report["sessions"]
    dose_block = report["dose"]
    lines = [
        f"[{name}] {data['rows']} 行 / {data['span_hours']:.1f} h；"
        f"协议 {protocol['errors']} ERROR / {protocol['warnings']} WARN"
    ]

    closed_ok = [fit for fit in sessions["closed"] if fit["q_m3_h"] is not None]
    decay_ok = [fit for fit in sessions["decay"] if fit["q_m3_h"] is not None]
    if closed_ok:
        q = median(fit["q_m3_h"] for fit in closed_ok)
        lines.append(f"  闭窗 Q ≈ {q:.0f} m³/h（{len(closed_ok)} 段，R² 中位 "
                     f"{median(fit['r2'] or 0 for fit in closed_ok):.2f}）")
    else:
        lines.append("  闭窗 Q：未反推出来（无合格闭窗段）")
    if decay_ok:
        tau = median(fit["tau_min"] for fit in decay_ok if fit["tau_min"])
        q_open = median(fit["q_m3_h"] for fit in decay_ok)
        lines.append(f"  开窗 τ ≈ {tau:.1f} min，Q_open ≈ {q_open:.0f} m³/h"
                     f"（{len(decay_ok)} 次事件）")
    else:
        lines.append("  开窗 τ：未检测到衰减段")

    evaluation = report["prediction"]["evaluation"]
    if evaluation["n_events"]:
        lead = evaluation["lead_time_min"]
        mae = evaluation["mae_min"]
        lead_text = f"{lead:.1f}" if lead is not None else "—"
        mae_text = f"{mae:.1f}" if mae is not None else "—"
        lines.append(
            f"  TTC 评估：{evaluation['n_events']} 场，连续报出 {evaluation['n_used']} 场，"
            f"提前 {lead_text} min，MAE {mae_text} min"
        )
    else:
        lines.append("  TTC 评估：无穿越事件")

    observed = dose_block["observed"]
    lines.append(f"  暴露剂量（实测基线）：{observed['ppm_h']:.1f} ppm·h，"
                 f"超标 {observed['above_minutes']:.0f} min")
    if report["strategies"]:
        parts = " / ".join(
            f"{item['name']} {item['dose_ppm_h']:.1f}" for item in report["strategies"]
        )
        lines.append(f"  回放剂量：{parts} ppm·h；帕累托前沿：{', '.join(report['pareto']) or '—'}")
    for warning in report["warnings"]:
        lines.append(f"  ! {warning}")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="教室 CO₂ 数据的离线分析（回放/反推/TTC/剂量）")
    parser.add_argument("--in", dest="source", required=True, help="CSV 文件或目录")
    parser.add_argument("--out", type=Path, default=Path("out"), help="输出目录（默认 out）")
    parser.add_argument("--json", action="store_true", help="stdout 只输出 JSON")
    parser.add_argument("--quiet", action="store_true", help="不打印摘要")
    parser.add_argument("--c-th", type=float, default=1000.0, help="CO₂ 阈值 ppm（默认 1000）")
    parser.add_argument("--window", type=float, default=10.0, help="速率窗口分钟（默认 10）")
    parser.add_argument("--lead", type=float, default=15.0, help="评估用提前量窗口（默认 15 min）")
    parser.add_argument("--n-person", type=int, default=45, help="回放用的人数（默认 45）")
    parser.add_argument("--schedule", choices=("none", "sim"), default="none",
                        help="sim = 用 app.sim.SCHEDULE 的人数与课表（仅样例有意义）")
    parser.add_argument("--room-v", type=float, default=179.0, help="教室容积 m³（默认 179）")
    parser.add_argument("--c-out", type=float, default=420.0, help="室外本底 ppm（默认 420）")
    parser.add_argument("--g", type=float, default=0.019, help="人均呼出率 m³/(h·人)")
    parser.add_argument("--delta-t-out", type=float, default=10.0, help="室内外温差 K（默认 10）")
    parser.add_argument("--alpha", type=float, default=None,
                        help="有效热容系数；不给则用标定值，标定失败用 0.31")
    parser.add_argument("--no-replay", action="store_true", help="只做反推与剂量，不回放策略")
    args = parser.parse_args(argv)

    source = Path(args.source)
    if not source.exists():
        print(f"读不到路径：{source}", file=sys.stderr)
        return 2

    files = [source] if source.is_file() else list_csv_files(source)
    if not files:
        print(f"目录里没有 CSV：{source}", file=sys.stderr)
        return 2

    try:
        reports = [analyse_file(path, args) for path in files]
    except OSError as error:
        print(f"读取失败：{error}", file=sys.stderr)
        return 2
    except ValueError as error:
        print(f"数据不足以分析：{error}", file=sys.stderr)
        return 2

    if args.json:
        payload = reports[0] if len(reports) == 1 else {"schema": SCHEMA, "files": reports}
        sys.stdout.write(dump_json(payload))
        return 0 if all(report["protocol"]["passed"] for report in reports) else 1

    args.out.mkdir(parents=True, exist_ok=True)
    for path, report in zip(files, reports):
        (args.out / f"{path.stem}.json").write_text(dump_json(report), encoding="utf-8")
        if not args.quiet:
            for line in summary_lines(report):
                print(line)

    if len(reports) > 1:
        index = {
            "schema": SCHEMA,
            "files": [
                {
                    "file": report["file"],
                    "rows": report["data"]["rows"],
                    "errors": report["protocol"]["errors"],
                    "dose_observed_ppm_h": report["dose"]["observed"]["ppm_h"],
                    "q_closed_m3_h": _first_q(report["sessions"]["closed"]),
                    "q_open_m3_h": _first_q(report["sessions"]["decay"]),
                }
                for report in reports
            ],
            "totals": {
                "files": len(reports),
                "rows": sum(report["data"]["rows"] for report in reports),
                "dose_observed_ppm_h": sum(report["dose"]["observed"]["ppm_h"] for report in reports),
                "files_with_errors": sum(1 for report in reports if report["protocol"]["errors"]),
            },
        }
        (args.out / "index.json").write_text(dump_json(index), encoding="utf-8")
        if not args.quiet:
            print(f"索引：{args.out / 'index.json'}（{len(reports)} 个文件）")

    return 0 if all(report["protocol"]["passed"] for report in reports) else 1


def _first_q(fits: list[dict]) -> float | None:
    values = [fit["q_m3_h"] for fit in fits if fit["q_m3_h"] is not None]
    return median(values) if values else None


if __name__ == "__main__":
    raise SystemExit(main())
