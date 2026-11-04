"""防幻觉：AI 写出来的每个数字，都必须能在分析结果里找到。

为什么要这一层：模型最容易出的错不是"逻辑不通"，而是**数字看起来很像真的**——
把 9173.5 写成 9170，把"提前 4.0 分钟"写成"提前 10 分钟"，论文里没人会去核对。
这里做一件很笨但有效的事：把文字里的数字全部抠出来，逐个回查 JSON。

规则：

- 普通数字按"写法"比较：文字写 ``9173``，JSON 是 ``9173.438`` → 通过（四舍五入）；
  写 ``9170`` → 不通过。
- **百分数只认精确值**：写 ``42%``，就必须真有 42（或 0.42）。否则一个 41.8
  四舍五入就能把"降低 42%"这种编造的结论放过去。
- 日期/时间必须是 JSON 里出现过的字符串前缀。
- 行首序号（``1.`` / ``（2）``）先剥掉，不算数字。
- 校验是**保守**的：宁可误报一个，也不放过编造的数；误报时作者改个说法或加 ``--allow``。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.ai.context import allowed_number_sets, allowed_strings

DATETIME_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}(?:[ T]\d{1,2}:\d{2}(?::\d{2})?)?"
    r"|(?<![\d:])\d{1,2}:\d{2}(?::\d{2})?(?![\d:])"
)
NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")
LIST_MARKER_RE = re.compile(r"^[ \t]*(?:\d+[.)、]|[（(]\d+[）)])[ \t]*", re.MULTILINE)


@dataclass(frozen=True)
class VerifyResult:
    checked: int
    unmatched: list[str] = field(default_factory=list)
    missing_time: list[str] = field(default_factory=list)
    allowed_extra: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.unmatched and not self.missing_time

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "checked": self.checked,
            "unmatched": self.unmatched,
            "missing_time": self.missing_time,
            "allowed_extra": self.allowed_extra,
        }

    def summary(self) -> str:
        if self.ok:
            return f"数字核对通过：{self.checked} 个数字全部能在分析结果里找到"
        details = []
        if self.unmatched:
            details.append("数据里找不到的数字：" + "、".join(self.unmatched[:10]))
        if self.missing_time:
            details.append("数据里找不到的时间：" + "、".join(self.missing_time[:5]))
        return f"数字核对未通过（共 {self.checked} 个数字）。" + "；".join(details)


def verify_text(text: str, report: dict, *, allow: set[float] | None = None) -> VerifyResult:
    """核对一段 AI 文本。``allow`` 用于人工确认过的额外数字。"""
    extra = {float(value) for value in (allow or set())}
    exact, rounded = allowed_number_sets(report)
    exact |= extra
    rounded |= extra
    strings = allowed_strings(report)

    body = LIST_MARKER_RE.sub("", text)

    tokens: list[str] = []

    def _blank(match: re.Match) -> str:
        tokens.append(match.group(0))
        return " " * len(match.group(0))

    body = DATETIME_RE.sub(_blank, body)

    missing_time: list[str] = []
    for token in tokens:
        normalized = token.replace("T", " ")
        if not any(normalized in candidate or candidate.strip() == normalized for candidate in strings):
            missing_time.append(token)

    checked = 0
    unmatched: list[str] = []
    for match in NUMBER_RE.finditer(body):
        token = match.group(0)
        value, decimals = _parse(token)
        tail = body[match.end() : match.end() + 2]
        is_percent = "%" in tail
        checked += 1
        pool = exact if is_percent else rounded
        matched = (
            any(abs(candidate - value) < 1e-9 for candidate in pool)
            if is_percent
            else _matches(value, decimals, pool)
        )
        if not matched:
            unmatched.append(token + ("%" if is_percent else ""))

    return VerifyResult(
        checked=checked,
        unmatched=_dedupe(unmatched),
        missing_time=missing_time,
        allowed_extra=sorted(f"{value:g}" for value in extra),
    )


def extract_numbers(text: str) -> list[float]:
    """抠出文本里的数字（测试用，顺序保持出现顺序）。"""
    return [float(match.group(0)) for match in NUMBER_RE.finditer(LIST_MARKER_RE.sub("", text))]


def _parse(token: str) -> tuple[float, int]:
    if "." in token:
        decimals = len(token.split(".", 1)[1])
    else:
        decimals = 0
    return float(token), decimals


def _matches(value: float, decimals: int, pool: set[float]) -> bool:
    for candidate in pool:
        if round(candidate, decimals) == round(value, decimals):
            return True
    return False


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result
