"""Disk cache for model responses, so re-running a config costs nothing.

The key covers everything that can change the answer: model settings, system
prompt, the full message history, the tool schemas, and a sample index. The
sample index is how repeated runs of the same config get fresh answers
instead of three copies of the first one.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path

from ..tools import ToolSpec
from .base import ChatModel, ModelTurn


class ResponseCache:
    def __init__(self, directory: Path):
        self.directory = Path(directory)

    @staticmethod
    def key(payload: dict) -> str:
        blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def _path(self, key: str) -> Path:
        return self.directory / key[:2] / f"{key}.json"

    def get(self, key: str) -> dict | None:
        path = self._path(key)
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None  # a half-written file from a killed run; just call the model again

    def put(self, key: str, value: dict) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)


class CachedModel:
    """Wraps a ChatModel; identical requests are answered from disk."""

    def __init__(self, inner: ChatModel, cache: ResponseCache, sample: int = 0):
        self.inner = inner
        self.cache = cache
        self.sample = sample
        self.provider = inner.provider
        self.model = inner.model
        self.hits = 0
        self.misses = 0

    def cache_identity(self) -> dict:
        return self.inner.cache_identity()

    def complete(self, system: str, messages: list[dict], tools: list[ToolSpec]) -> ModelTurn:
        key = ResponseCache.key(
            {
                "model": self.inner.cache_identity(),
                "system": system,
                "messages": messages,
                "tools": [asdict(t) for t in tools],
                "sample": self.sample,
            }
        )
        stored = self.cache.get(key)
        if stored is not None:
            self.hits += 1
            turn = ModelTurn.from_dict(stored)
            turn.cached = True
            return turn
        turn = self.inner.complete(system, messages, tools)
        self.misses += 1
        self.cache.put(key, turn.to_dict())
        return turn
