"""把分析结果压成"给模型看的一页事实"。

为什么不把整份 JSON 丢过去：

- 模型看到 1440 个点、10 段回归、10 次事件，会开始"总结趋势"，而趋势该由算法算；
- 上下文越长越贵、越容易漏掉关键数字；
- 这里只保留**已经算好、可核对**的标量，模型负责讲人话，不负责算数。

同时提供 :func:`allowed_numbers`：报告里出现过的所有数字。AI 写出来的每个数字
都要能在里面找到（见 :mod:`app.ai.verify`），这是防幻觉的底线。
"""

from __future__ import annotations

from typing import Any

DASH = "—"


def _num(value: Any, digits: int = 1) -> str:
    if value is None:
        return DASH
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _pct(value: Any, digits: int = 1) -> str:
    if not isinstance(value, (int, float)):
        return DASH
    return f"{value * 100:.{digits}f}%"


def build_context(report: dict, *, max_sessions: int = 4, max_events: int = 5) -> str:
    """把一份 ``tools/analyze.py`` 的 JSON 变成中文要点（确定性，无随机）。"""
    data = report.get("data", {})
    source = report.get("source", {})
    room = report.get("room", {})
    sessions = report.get("sessions", {})
    prediction = report.get("prediction", {})
    evaluation = prediction.get("evaluation", {})
    dose = report.get("dose", {})
    observed = dose.get("observed", {})
    thermal = report.get("thermal", {})
    alpha = thermal.get("alpha", {})
    protocol = report.get("protocol", {})

    lines: list[str] = ["【数据】"]

    measured = "实测" if source.get("is_measured") else "非实测（样例/回放，只能用于方法验证）"
    lines.append(f"- 文件：{report.get('file', DASH)}；来源：{measured}；数据点 {_num(data.get('rows'))} 条，"
                 f"跨度 {_num(data.get('span_hours'))} 小时；CO₂ 有效 {_num(data.get('co2_valid'))} 条，"
                 f"空值 {_num(data.get('empty_co2'))} 条，坏行 {_num(data.get('bad_lines'))} 条")
    lines.append(f"- 协议校验：{_num(protocol.get('errors'))} 条 ERROR、{_num(protocol.get('warnings'))} 条 WARN，"
                 f"结论 {'通过' if protocol.get('passed') else '未通过'}")

    lines.append(
        f"- 房间参数：容积 {_num(room.get('V_m3'))} m³，室外本底 {_num(room.get('c_out_ppm'))} ppm，"
        f"人均呼出 {_num(room.get('G_m3_h_person'), 3)} m³/(h·人)，"
        f"闭窗换气 {_num(room.get('q_closed_m3_h'))} m³/h，开窗换气 {_num(room.get('q_open_m3_h'))} m³/h"
    )

    closed = [fit for fit in sessions.get("closed", []) if fit.get("q_m3_h") is not None]
    if closed:
        lines.append("【反推·闭窗段】")
        for fit in closed[:max_sessions]:
            lines.append(
                f"- Q={_num(fit.get('q_m3_h'))} m³/h，τ={_num(fit.get('tau_min'))} min，"
                f"R²={_num(fit.get('r2'), 2)}，人数估计={_num(fit.get('n_person_est'))} 人"
            )
        if len(closed) > max_sessions:
            lines.append(f"- 另有 {len(closed) - max_sessions} 段同法结果（略）")

    decay = [fit for fit in sessions.get("decay", []) if fit.get("q_m3_h") is not None]
    if decay:
        lines.append("【反推·开窗段】")
        for fit in decay[:max_events]:
            lines.append(
                f"- τ={_num(fit.get('tau_min'))} min，Q_open={_num(fit.get('q_m3_h'))} m³/h，R²={_num(fit.get('r2'), 2)}"
            )
        if len(decay) > max_events:
            lines.append(f"- 另有 {len(decay) - max_events} 次事件同法结果（略）")

    lines.append("【TTC 预测】")
    lines.append(
        f"- 阈值 {_num(prediction.get('c_th_ppm'))} ppm，窗口 {_num(prediction.get('window_min'))} 分钟；"
        f"穿越事件 {_num(evaluation.get('n_events'))} 场，连续报出 {_num(evaluation.get('n_used'))} 场，"
        f"提前量中位 {_num(evaluation.get('lead_time_min'))} 分钟，预测误差 MAE {_num(evaluation.get('mae_min'))} 分钟"
    )

    lines.append("【暴露剂量（实测基线）】")
    lines.append(
        f"- D={_num(observed.get('ppm_h'))} ppm·h；超标 {_num(observed.get('above_minutes'))} 分钟；"
        f"均值 {_num(observed.get('mean_ppm'))} ppm，峰值 {_num(observed.get('peak_ppm'))} ppm，"
        f"覆盖率 {_pct(observed.get('coverage'))}"
    )

    strategies = report.get("strategies", [])
    if strategies:
        lines.append("【三策略回放（模型推演，不是对照实验）】")
        for item in strategies:
            lines.append(
                f"- {item.get('name')}（{item.get('kind')}）：剂量 {_num(item.get('dose_ppm_h'))} ppm·h，"
                f"开窗 {_num(item.get('open_minutes'))} 分钟，{_num(item.get('n_openings'))} 次，"
                f"峰值 {_num(item.get('peak_ppm'))} ppm"
            )
        if report.get("pareto"):
            lines.append(f"- 帕累托前沿：{', '.join(report['pareto'])}")

    if thermal.get("n_events"):
        lines.append("【温度代价】")
        lines.append(
            f"- 开窗事件 {_num(thermal.get('n_events'))} 次；单次温降（折算 10 分钟）中位 "
            f"{_num(thermal.get('drop_per_10min_c'), 2)} ℃；"
            f"有效热容系数 α={_num(alpha.get('alpha'), 3)}"
        )

    if report.get("warnings"):
        lines.append("【数据缺口（讲结论时必须提）】")
        lines.extend(f"- {item}" for item in report["warnings"])
    if report.get("notes"):
        lines.append("【口径（引用时必须保留）】")
        lines.extend(f"- {item}" for item in report["notes"])

    return "\n".join(lines)


def _walk_numbers(node: Any, out: set[float]) -> None:
    if isinstance(node, bool):
        return
    if isinstance(node, (int, float)):
        out.add(float(node))
        return
    if isinstance(node, dict):
        for value in node.values():
            _walk_numbers(value, out)
        return
    if isinstance(node, (list, tuple)):
        for value in node:
            _walk_numbers(value, out)


def allowed_number_sets(report: dict) -> tuple[set[float], set[float]]:
    """返回 ``(exact, rounded)``。

    - ``exact``：报告里"本来就这个数"的值，加上百分比换算（``0.996 → 99.6``）、取负、
      三位小数以内的原值。**百分数只认这一套**——"降低了 42%"必须真有 42，
      不能因为某个 41.8 四舍五入成 42 就放行。
    - ``rounded``：``exact`` 再加上按 0/1/2/3 位小数的取整结果，供普通数字
      （``9173.438 → 9173``）使用。
    """
    raw: set[float] = set()
    _walk_numbers(report, raw)

    exact: set[float] = set()
    for value in raw:
        exact.add(value)
        exact.add(-value)
        exact.add(round(value, 3))
        if 0.0 <= value <= 1.0:
            exact.add(round(value * 100.0, 3))

    rounded = set(exact)
    for value in exact:
        for digits in (0, 1, 2, 3):
            rounded.add(round(value, digits))
        if 0.0 <= value <= 1.0:
            for digits in (0, 1, 2):
                rounded.add(round(value * 100.0, digits))
    return exact, rounded


def allowed_numbers(report: dict) -> set[float]:
    """报告里出现过的全部数字，外加它们的常见写法（百分比、取整、负数）。"""
    _, rounded = allowed_number_sets(report)
    return rounded


def _walk_strings(node: Any, out: set[str]) -> None:
    if isinstance(node, str):
        out.add(node)
        out.add(node.replace("T", " "))
        return
    if isinstance(node, dict):
        for value in node.values():
            _walk_strings(value, out)
        return
    if isinstance(node, (list, tuple)):
        for value in node:
            _walk_strings(value, out)


def allowed_strings(report: dict) -> set[str]:
    """报告里出现过的字符串（日期、文件名、口径说明），用来核对 AI 引用的时间。"""
    out: set[str] = set()
    _walk_strings(report, out)
    return out
