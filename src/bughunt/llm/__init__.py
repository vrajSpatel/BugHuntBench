"""Thin wrapper over the model providers. See base.py for the message format."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .base import ChatModel, ModelError, ModelTurn, ToolCall, Usage

if TYPE_CHECKING:
    from ..config import ModelConfig

__all__ = ["ChatModel", "ModelError", "ModelTurn", "ToolCall", "Usage", "make_model"]

OPENAI_COMPATIBLE = {"openai", "ollama", "gemini", "groq", "openrouter"}


def make_model(cfg: ModelConfig) -> ChatModel:
    if cfg.provider == "heuristic":
        from .heuristic import HeuristicReviewer

        return HeuristicReviewer(cfg.name)
    if cfg.provider == "anthropic":
        from .anthropic_client import AnthropicModel

        return AnthropicModel(
            cfg.name,
            max_tokens=cfg.max_tokens,
            effort=cfg.effort,
            requests_per_minute=cfg.requests_per_minute,
        )
    if cfg.provider in OPENAI_COMPATIBLE:
        from .openai_client import OpenAICompatModel

        return OpenAICompatModel(
            cfg.name,
            provider=cfg.provider,
            base_url=cfg.base_url,
            api_key_env=cfg.api_key_env,
            max_tokens=cfg.max_tokens,
            temperature=cfg.temperature,
            requests_per_minute=cfg.requests_per_minute,
        )
    raise ValueError(f"unknown provider {cfg.provider!r}")
