"""Token prices, so every run reports dollars next to tokens."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from ..paths import CONFIGS_DIR
from .base import Usage

FREE_PROVIDERS = {"heuristic", "scripted", "ollama"}


@dataclass(frozen=True)
class Price:
    """USD per million tokens."""

    input: float
    output: float
    cache_read: float | None = None
    cache_write: float | None = None

    def cost(self, usage: Usage) -> float:
        cache_read = self.input if self.cache_read is None else self.cache_read
        cache_write = self.input if self.cache_write is None else self.cache_write
        return (
            usage.input_tokens * self.input
            + usage.output_tokens * self.output
            + usage.cache_read_tokens * cache_read
            + usage.cache_write_tokens * cache_write
        ) / 1_000_000


FREE = Price(0.0, 0.0, 0.0, 0.0)


def load_prices(path: Path = CONFIGS_DIR / "pricing.toml") -> dict[str, Price]:
    if not path.exists():
        return {}
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return {key: Price(**values) for key, values in data.items()}


def price_for(provider: str, model: str, prices: dict[str, Price] | None = None) -> Price | None:
    """Price for provider/model, FREE for local providers, None if unknown."""
    if provider in FREE_PROVIDERS:
        return FREE
    prices = load_prices() if prices is None else prices
    return prices.get(f"{provider}/{model}")
