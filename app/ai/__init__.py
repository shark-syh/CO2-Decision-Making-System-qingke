"""AI 辅助层（离线）：把已经算好的数字讲成人话，不参与任何计算与决策。

位置：``tools/analyze.py`` 之后、写报告之前。详见 ``docs/ai.md``。

- :mod:`app.ai.context` —— 把分析 JSON 压成"一页事实"
- :mod:`app.ai.prompts` —— 系统提示与三种任务（讲解 / 问答 / 答辩）
- :mod:`app.ai.client` —— OpenAI 兼容客户端（可注入、带缓存、无 key 降级）
- :mod:`app.ai.verify` —— 数字回查，防模型编数

红线（docs/decisions.md D12）：不进实时页面、不进浮层、不进决策算法；
生成的文字必须过数字核对，并且必须披露"AI 辅助"。
"""

from __future__ import annotations

from app.ai.client import AIConfig, AIUnavailable, ChatResult, chat
from app.ai.context import allowed_numbers, allowed_strings, build_context
from app.ai.prompts import TASKS, build_messages, build_user_prompt, render_prompt
from app.ai.verify import VerifyResult, verify_text

__all__ = [
    "AIConfig",
    "AIUnavailable",
    "ChatResult",
    "TASKS",
    "VerifyResult",
    "allowed_numbers",
    "allowed_strings",
    "build_context",
    "build_messages",
    "build_user_prompt",
    "chat",
    "render_prompt",
    "verify_text",
]
