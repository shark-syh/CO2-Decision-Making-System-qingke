"""提示词：把"能写什么、不能写什么"写死在系统消息里。

三条硬约束对应 docs/decisions.md：

- **D11** 回放是模型推演，文字里必须带"（模型推演）"，不许写成"对照实验"；
- **D4** 非实测数据必须带"非实测"；
- 数字只能来自【数据】，不许估算——写完还要过一遍 :func:`app.ai.verify.verify_text`。
"""

from __future__ import annotations

TASKS = ("summary", "qa", "defense")

SYSTEM_PROMPT = """你是"基于 CO₂ 与温湿度的教室通风决策系统"项目的数据讲解助手。
你的读者是两名高中生和他们的指导教师，他们要把这些数字写进研究报告和答辩稿。

硬规则（违反任何一条都算失败）：
1. 只能使用【数据】里出现过的数字。需要的数据里没有时，直接写"数据里没有这一项"，
   不许估算、不许推测、不许编造，也不许用"大约""左右"把编的数糊过去。
2. 每个判断后面必须跟一个具体数字做证据。禁止写"效果很好""显著改善"这类没有数字的评价。
3. 严格区分"实测"与"模型推演"：凡是来自 strategies 的数字，必须写成"（模型推演）"；
   数据被标为非实测时，第一段必须写明"以下数字来自非实测数据，仅用于方法验证"。
4. 不替作者下研究结论，不给"应该开窗""建议每天开三次"这类行动建议——那是作者的判断。
   你只描述数据之间的关系。
5. 不引用任何文献、标准号、法规条款（除非【数据】或【补充材料】里明确给出），
   不许编造参考文献。
6. 输出中文 Markdown；不用一级标题（#），最多用到三级标题；不使用 emoji。

风格：短句、具体、可核对。宁可少写一句，也不写一句没有出处的判断。"""

TASK_INSTRUCTIONS = {
    "summary": (
        "任务：写一段数据讲解，供研究报告的结果小节直接改写使用。\n"
        "结构（四段，不要编号列表）：\n"
        "1) 数据是什么：文件、时长、条数、空值与坏行、是否实测；\n"
        "2) 反推到了什么：闭窗换气量 Q、开窗时间常数 τ、人数估计；\n"
        "3) 暴露与预警：剂量、超标时长、峰值、TTC 的提前量与误差；\n"
        "4) 三策略对比（模型推演）与数据缺口。\n"
        "总长 500–700 字。"
    ),
    "qa": (
        "任务：回答作者的问题。\n"
        "格式：先用一句话给结论，再列 2–4 条证据（每条带数字），最后一句写这个结论的局限。\n"
        "如果【数据】不足以回答，就明确说缺哪一项数据、需要补什么，不要绕。"
    ),
    "defense": (
        "任务：模拟答辩。生成 12 个评委最可能追问的问题，并为每个问题写 2–3 句答法。\n"
        "要求：问题必须能从【数据】或【补充材料】里问到点子上（阈值怎么定的、Q 怎么反推的、\n"
        "三种策略是不是真的做过、模型推演凭什么可信、样本够不够、温度代价为什么这么算）。\n"
        "答法必须诚实：没有做的实验就说「没做，下一步补」，不要编实验结果。"
    ),
}


def build_user_prompt(
    *,
    task: str,
    context: str,
    question: str | None = None,
    extra: str | None = None,
) -> str:
    if task not in TASK_INSTRUCTIONS:
        raise ValueError(f"未知任务: {task}")

    parts = [context.strip()]
    if extra:
        parts.append("【补充材料】\n" + extra.strip())
    parts.append("【任务】\n" + TASK_INSTRUCTIONS[task])
    if task == "qa":
        if not question:
            raise ValueError("qa 任务需要 --ask 问题")
        parts.append("【作者的问题】\n" + question.strip())
    return "\n\n".join(parts)


def build_messages(
    *,
    task: str,
    context: str,
    question: str | None = None,
    extra: str | None = None,
) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": build_user_prompt(task=task, context=context, question=question, extra=extra)},
    ]


def render_prompt(messages: list[dict[str, str]]) -> str:
    """给"不联网只预览"用的纯文本。"""
    blocks = [f"### {message['role']}\n{message['content']}" for message in messages]
    return "\n\n".join(blocks) + "\n"
