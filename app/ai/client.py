"""OpenAI 兼容的对话客户端（只用标准库）。

设计上刻意做小：

- **可注入** ``transport``：测试里不联网，直接给一个假函数；
- **有磁盘缓存**：同样的提示词 + 同样的模型，第二次直接读缓存，省钱且可复现；
- **无 key 明确降级**：抛 :class:`AIUnavailable`，由 CLI 决定"只打印提示词"还是报错退出；
- **不把 key 写进仓库**：只从环境变量读，文档里写明怎么设。

默认对接 DeepSeek（OpenAI 兼容协议）；换供应商只要改 ``VENT_AI_BASE_URL`` / ``VENT_AI_MODEL``。
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib import error, request

DEFAULT_BASE_URL = "https://api.deepseek.com/v1"
DEFAULT_MODEL = "deepseek-chat"
ENV_KEY = "VENT_AI_KEY"
ENV_BASE_URL = "VENT_AI_BASE_URL"
ENV_MODEL = "VENT_AI_MODEL"

Transport = Callable[[str, dict[str, str], dict[str, Any], float], dict[str, Any]]


class AIUnavailable(RuntimeError):
    """没有配置 key、网络失败或服务端报错。CLI 据此决定降级方式。"""


@dataclass(frozen=True)
class AIConfig:
    api_key: str | None = None
    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL
    timeout_s: float = 90.0
    temperature: float = 0.2
    max_tokens: int = 1600

    @property
    def ready(self) -> bool:
        return bool(self.api_key)

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "AIConfig":
        env = os.environ if environ is None else environ
        return cls(
            api_key=(env.get(ENV_KEY) or "").strip() or None,
            base_url=(env.get(ENV_BASE_URL) or DEFAULT_BASE_URL).strip().rstrip("/"),
            model=(env.get(ENV_MODEL) or DEFAULT_MODEL).strip(),
        )


@dataclass(frozen=True)
class ChatResult:
    text: str
    model: str
    cached: bool
    usage: dict[str, Any] | None = None


def chat(
    messages: list[dict[str, str]],
    config: AIConfig,
    *,
    transport: Transport | None = None,
    cache_dir: str | Path | None = None,
) -> ChatResult:
    """发一次对话请求；命中缓存时不联网。"""
    key = cache_key(messages, config)
    folder = Path(cache_dir) if cache_dir is not None else default_cache_dir()
    cached = _read_cache(folder / f"{key}.json")
    if cached is not None:
        return ChatResult(text=cached["text"], model=cached.get("model", config.model),
                          cached=True, usage=cached.get("usage"))

    if not config.ready:
        raise AIUnavailable(
            f"没有配置 {ENV_KEY}。设置方法（PowerShell）：$env:{ENV_KEY} = \"sk-...\"；"
            "或者先用 `python tools/ai.py prompt` 只导出提示词。"
        )

    payload = build_payload(messages, config)
    sender = transport or _post_json
    try:
        data = sender(f"{config.base_url}/chat/completions", _headers(config), payload, config.timeout_s)
    except AIUnavailable:
        raise
    except Exception as exc:  # 网络/解析错误统一成一种异常，CLI 好处理
        raise AIUnavailable(f"请求失败：{exc}") from exc

    text = _extract_text(data)
    usage = data.get("usage") if isinstance(data, dict) else None
    _write_cache(folder / f"{key}.json", {
        "text": text,
        "model": config.model,
        "usage": usage,
        "messages": len(messages),
    })
    return ChatResult(text=text, model=config.model, cached=False, usage=usage)


def build_payload(messages: list[dict[str, str]], config: AIConfig) -> dict[str, Any]:
    return {
        "model": config.model,
        "messages": messages,
        "temperature": config.temperature,
        "max_tokens": config.max_tokens,
        "stream": False,
    }


def cache_key(messages: list[dict[str, str]], config: AIConfig) -> str:
    material = json.dumps(
        {
            "messages": messages,
            "model": config.model,
            "temperature": config.temperature,
            "max_tokens": config.max_tokens,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:20]


def default_cache_dir() -> Path:
    return Path(__file__).resolve().parents[2] / ".cache" / "ai"


def _headers(config: AIConfig) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {config.api_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def _post_json(url: str, headers: dict[str, str], payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = request.Request(url, data=body, headers=headers, method="POST")
    try:
        with request.urlopen(req, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise AIUnavailable(f"服务端返回 HTTP {exc.code}：{detail}") from exc
    except error.URLError as exc:
        raise AIUnavailable(f"连不上 {url}：{exc.reason}") from exc


def _extract_text(data: Any) -> str:
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise AIUnavailable(f"响应格式不认识：{str(data)[:200]}") from exc
    if not isinstance(content, str) or not content.strip():
        raise AIUnavailable("模型返回了空内容")
    return content.strip()


def _read_cache(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _write_cache(path: Path, payload: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        return  # 缓存写不进去不影响主流程
