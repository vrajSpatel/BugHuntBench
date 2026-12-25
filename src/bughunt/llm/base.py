"""Provider-neutral types for the model wrapper.

Messages in the agent loop are plain dicts, so they go straight into the
response cache and the traces without any conversion:

    {"role": "user", "content": "..."}
    {"role": "assistant", "content": "...", "tool_calls": [{"id", "name", "arguments"}],
     "raw": <provider-native content or None>, "raw_provider": "anthropic" | None}
    {"role": "tool", "tool_call_id": "...", "name": "...", "content": "...", "is_error": False}

`raw` keeps the provider's own assistant content so it can be replayed
unchanged. Anthropic needs this: thinking blocks must be sent back exactly as
they came.
"""

from __future__ import annotations

import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

from ..tools import ToolSpec


class ModelError(RuntimeError):
    """The model call failed in a way the agent can't recover from."""


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict
    parse_error: str | None = None  # set when the arguments weren't valid JSON

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Usage:
    input_tokens: int = 0  # input billed at the normal rate
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.cache_read_tokens + other.cache_read_tokens,
            self.cache_write_tokens + other.cache_write_tokens,
        )

    @property
    def total_input(self) -> int:
        return self.input_tokens + self.cache_read_tokens + self.cache_write_tokens

    @property
    def total(self) -> int:
        return self.total_input + self.output_tokens

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict | None) -> Usage:
        return cls(**(data or {}))


@dataclass
class ModelTurn:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    stop_reason: str = "end_turn"
    raw: Any = None
    raw_provider: str | None = None
    cached: bool = False

    def to_message(self) -> dict:
        return {
            "role": "assistant",
            "content": self.text,
            "tool_calls": [{"id": c.id, "name": c.name, "arguments": c.arguments} for c in self.tool_calls],
            "raw": self.raw,
            "raw_provider": self.raw_provider,
        }

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "tool_calls": [c.to_dict() for c in self.tool_calls],
            "usage": self.usage.to_dict(),
            "stop_reason": self.stop_reason,
            "raw": self.raw,
            "raw_provider": self.raw_provider,
        }

    @classmethod
    def from_dict(cls, data: dict) -> ModelTurn:
        return cls(
            text=data.get("text", ""),
            tool_calls=[ToolCall(**c) for c in data.get("tool_calls", [])],
            usage=Usage.from_dict(data.get("usage")),
            stop_reason=data.get("stop_reason", "end_turn"),
            raw=data.get("raw"),
            raw_provider=data.get("raw_provider"),
        )


class ChatModel(Protocol):
    provider: str
    model: str

    def complete(self, system: str, messages: list[dict], tools: list[ToolSpec]) -> ModelTurn: ...

    def cache_identity(self) -> dict:
        """Settings that change the output. Part of the response-cache key."""
        ...


class RateLimiter:
    """Spaces calls out to stay under a requests-per-minute limit (free tiers)."""

    def __init__(self, requests_per_minute: float | None):
        self.interval = 60.0 / requests_per_minute if requests_per_minute else 0.0
        self._last = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        if not self.interval:
            return
        with self._lock:
            delay = self._last + self.interval - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self._last = time.monotonic()
