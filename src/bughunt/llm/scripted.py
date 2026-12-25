"""A fake model that replays a fixed script. Only used in tests."""

from __future__ import annotations

import copy

from ..tools import ToolSpec
from .base import ModelTurn, ToolCall, Usage


def tool_turn(*calls: tuple[str, dict], text: str = "", tokens: tuple[int, int] = (100, 20)) -> ModelTurn:
    """Build a turn that calls the given tools, e.g. tool_turn(("run_tests", {}))."""
    return ModelTurn(
        text=text,
        tool_calls=[ToolCall(id=f"call_{i}_{name}", name=name, arguments=args) for i, (name, args) in enumerate(calls)],
        usage=Usage(input_tokens=tokens[0], output_tokens=tokens[1]),
        stop_reason="tool_use",
    )


def final_turn(text: str = "Done.", tokens: tuple[int, int] = (100, 20)) -> ModelTurn:
    return ModelTurn(text=text, usage=Usage(input_tokens=tokens[0], output_tokens=tokens[1]))


class ScriptedModel:
    provider = "scripted"

    def __init__(self, turns: list[ModelTurn], model: str = "script"):
        self.model = model
        self._turns = list(turns)
        self.requests: list[dict] = []

    def cache_identity(self) -> dict:
        return {"provider": self.provider, "model": self.model}

    def complete(self, system: str, messages: list[dict], tools: list[ToolSpec]) -> ModelTurn:
        self.requests.append({"system": system, "messages": copy.deepcopy(messages), "tools": [t.name for t in tools]})
        if not self._turns:
            return final_turn("(script exhausted)")
        return self._turns.pop(0)
