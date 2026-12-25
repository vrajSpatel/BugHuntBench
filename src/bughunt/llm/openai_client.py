"""OpenAI Chat Completions adapter.

Most free options speak this API too, so one adapter covers them all: Ollama
on your own machine, and the free tiers of Gemini, Groq and OpenRouter.
"""

from __future__ import annotations

import json
import os
from typing import Any

from ..tools import ToolSpec
from .base import ModelError, ModelTurn, RateLimiter, ToolCall, Usage

PRESETS: dict[str, dict[str, str | None]] = {
    "openai": {"base_url": None, "key_env": "OPENAI_API_KEY"},
    "ollama": {"base_url": "http://localhost:11434/v1", "key_env": None, "default_key": "ollama"},
    "gemini": {"base_url": "https://generativelanguage.googleapis.com/v1beta/openai/", "key_env": "GEMINI_API_KEY"},
    "groq": {"base_url": "https://api.groq.com/openai/v1", "key_env": "GROQ_API_KEY"},
    "openrouter": {"base_url": "https://openrouter.ai/api/v1", "key_env": "OPENROUTER_API_KEY"},
}


def to_openai_tools(tools: list[ToolSpec]) -> list[dict]:
    return [
        {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}
        for t in tools
    ]


def to_openai_messages(system: str, messages: list[dict]) -> list[dict]:
    out: list[dict] = [{"role": "system", "content": system}]
    for msg in messages:
        role = msg["role"]
        if role == "user":
            out.append({"role": "user", "content": msg["content"]})
        elif role == "assistant":
            entry: dict[str, Any] = {"role": "assistant", "content": msg.get("content") or None}
            if msg.get("tool_calls"):
                entry["tool_calls"] = [
                    {
                        "id": call["id"],
                        "type": "function",
                        "function": {"name": call["name"], "arguments": json.dumps(call["arguments"])},
                    }
                    for call in msg["tool_calls"]
                ]
            out.append(entry)
        elif role == "tool":
            out.append({"role": "tool", "tool_call_id": msg["tool_call_id"], "content": msg["content"]})
        else:
            raise ValueError(f"unexpected role {role!r}")
    return out


def from_openai_response(response: Any) -> ModelTurn:
    if not response.choices:
        raise ModelError("empty response (no choices)")
    choice = response.choices[0]
    message = choice.message
    calls = []
    for i, tc in enumerate(message.tool_calls or []):
        raw_args = tc.function.arguments or "{}"
        error = None
        try:
            args = json.loads(raw_args)
            if not isinstance(args, dict):
                args, error = {}, "arguments must be a JSON object"
        except json.JSONDecodeError as exc:
            args, error = {}, f"arguments were not valid JSON ({exc.msg})"
        calls.append(ToolCall(id=tc.id or f"call_{i}", name=tc.function.name, arguments=args, parse_error=error))

    usage = Usage()
    if response.usage is not None:
        details = getattr(response.usage, "prompt_tokens_details", None)
        cached = (getattr(details, "cached_tokens", 0) or 0) if details else 0
        usage = Usage(
            input_tokens=(response.usage.prompt_tokens or 0) - cached,
            output_tokens=response.usage.completion_tokens or 0,
            cache_read_tokens=cached,
        )
    return ModelTurn((message.content or "").strip(), calls, usage, choice.finish_reason or "stop")


class OpenAICompatModel:
    def __init__(
        self,
        model: str,
        provider: str = "openai",
        base_url: str | None = None,
        api_key_env: str | None = None,
        max_tokens: int = 4096,
        temperature: float | None = 0.0,
        requests_per_minute: float | None = None,
        client: Any = None,
    ):
        preset = PRESETS.get(provider, {})
        self.provider = provider
        self.model = model
        self.base_url = base_url or preset.get("base_url")
        self.max_tokens = max_tokens
        self.temperature = temperature
        self._limiter = RateLimiter(requests_per_minute)
        if client is None:
            key_env = api_key_env or preset.get("key_env")
            api_key = (os.environ.get(key_env) if key_env else None) or preset.get("default_key")
            if not api_key:
                raise ModelError(f"{provider}: no API key. Put {key_env}=... in your .env file.")
            from openai import OpenAI

            # local models on a CPU can take minutes per step, hence the long timeout
            client = OpenAI(api_key=api_key, base_url=self.base_url, max_retries=6, timeout=900)
        self._client = client

    def cache_identity(self) -> dict:
        return {
            "provider": self.provider,
            "model": self.model,
            "base_url": self.base_url,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
        }

    def complete(self, system: str, messages: list[dict], tools: list[ToolSpec]) -> ModelTurn:
        self._limiter.wait()
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": to_openai_messages(system, messages),
            "tools": to_openai_tools(tools),
        }
        # OpenAI's own newer models want max_completion_tokens; the compatible
        # servers (Ollama, Gemini, Groq) still expect max_tokens
        kwargs["max_completion_tokens" if self.provider == "openai" else "max_tokens"] = self.max_tokens
        if self.temperature is not None:
            kwargs["temperature"] = self.temperature
        return from_openai_response(self._client.chat.completions.create(**kwargs))
