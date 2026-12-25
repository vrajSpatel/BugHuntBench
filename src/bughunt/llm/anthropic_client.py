"""Anthropic Messages API adapter (native tool use)."""

from __future__ import annotations

from typing import Any

from ..tools import ToolSpec
from .base import ModelTurn, RateLimiter, ToolCall, Usage


def to_anthropic_tools(tools: list[ToolSpec]) -> list[dict]:
    return [{"name": t.name, "description": t.description, "input_schema": t.parameters} for t in tools]


def to_anthropic_messages(messages: list[dict]) -> list[dict]:
    out: list[dict] = []
    for msg in messages:
        role = msg["role"]
        if role == "user":
            out.append({"role": "user", "content": msg["content"]})
        elif role == "assistant":
            if msg.get("raw_provider") == "anthropic" and msg.get("raw"):
                content: Any = msg["raw"]  # replay as-is, thinking blocks included
            else:
                content = []
                if msg.get("content"):
                    content.append({"type": "text", "text": msg["content"]})
                for call in msg.get("tool_calls", []):
                    content.append({"type": "tool_use", "id": call["id"], "name": call["name"], "input": call["arguments"]})
            out.append({"role": "assistant", "content": content})
        elif role == "tool":
            block = {"type": "tool_result", "tool_use_id": msg["tool_call_id"], "content": msg["content"]}
            if msg.get("is_error"):
                block["is_error"] = True
            # all results for one assistant turn go back in a single user message
            prev = out[-1] if out else None
            if prev and prev["role"] == "user" and isinstance(prev["content"], list):
                prev["content"].append(block)
            else:
                out.append({"role": "user", "content": [block]})
        else:
            raise ValueError(f"unexpected role {role!r}")
    return out


def from_anthropic_response(response: Any) -> ModelTurn:
    raw = [block.model_dump(mode="json", exclude_none=True) for block in response.content]
    text = "\n".join(block.text for block in response.content if block.type == "text").strip()
    calls = [
        ToolCall(id=block.id, name=block.name, arguments=dict(block.input or {}))
        for block in response.content
        if block.type == "tool_use"
    ]
    u = response.usage
    usage = Usage(
        input_tokens=u.input_tokens or 0,
        output_tokens=u.output_tokens or 0,
        cache_read_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
        cache_write_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
    )
    return ModelTurn(text, calls, usage, response.stop_reason or "end_turn", raw=raw, raw_provider="anthropic")


class AnthropicModel:
    provider = "anthropic"

    def __init__(
        self,
        model: str,
        max_tokens: int = 16_000,
        effort: str | None = None,
        requests_per_minute: float | None = None,
        client: Any = None,
    ):
        if client is None:
            import anthropic

            # no api_key argument: the SDK reads ANTHROPIC_API_KEY or an `ant auth login` profile
            client = anthropic.Anthropic(max_retries=6, timeout=600)
        self._client = client
        self.model = model
        self.max_tokens = max_tokens
        self.effort = effort
        self._limiter = RateLimiter(requests_per_minute)

    def cache_identity(self) -> dict:
        return {"provider": self.provider, "model": self.model, "max_tokens": self.max_tokens, "effort": self.effort}

    def complete(self, system: str, messages: list[dict], tools: list[ToolSpec]) -> ModelTurn:
        self._limiter.wait()
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": to_anthropic_messages(messages),
            "tools": to_anthropic_tools(tools),
            # automatic prompt caching: each step re-sends the whole history,
            # so caching the prefix cuts input cost a lot on long reviews
            "cache_control": {"type": "ephemeral"},
        }
        if self.effort:
            kwargs["output_config"] = {"effort": self.effort}
        return from_anthropic_response(self._client.messages.create(**kwargs))
