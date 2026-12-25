"""Step-by-step JSONL traces of a review: one line per model call or tool call."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .llm.base import ModelTurn, ToolCall
    from .tools import ToolResult

RESULT_KEEP = 4000  # enough for error analysis, small enough to commit


class TraceWriter:
    def __init__(self, path: Path | None = None):
        self.path = path
        self.events: list[dict] = []
        self._fh = None
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            self._fh = path.open("w", encoding="utf-8")

    def _write(self, event: dict) -> None:
        self.events.append(event)
        if self._fh:
            self._fh.write(json.dumps(event, ensure_ascii=False) + "\n")
            self._fh.flush()

    def model_step(self, step: int, turn: ModelTurn, seconds: float) -> None:
        self._write(
            {
                "step": step,
                "type": "model",
                "seconds": round(seconds, 3),
                "input_tokens": turn.usage.total_input,
                "output_tokens": turn.usage.output_tokens,
                "cache_read_tokens": turn.usage.cache_read_tokens,
                "cached_response": turn.cached,
                "stop_reason": turn.stop_reason,
                "text": turn.text,
                "tool_calls": [{"name": c.name, "arguments": c.arguments} for c in turn.tool_calls],
            }
        )

    def tool_step(self, step: int, call: ToolCall, result: ToolResult, seconds: float) -> None:
        self._write(
            {
                "step": step,
                "type": "tool",
                "tool": call.name,
                "arguments": call.arguments,
                "result_chars": len(result.content),
                "is_error": result.is_error,
                "seconds": round(seconds, 3),
                "result": result.content[:RESULT_KEEP],
            }
        )

    def note(self, **fields) -> None:
        self._write({"type": "note", **fields})

    def close(self) -> None:
        if self._fh:
            self._fh.close()
            self._fh = None

    def __enter__(self) -> TraceWriter:
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def read_trace(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]
