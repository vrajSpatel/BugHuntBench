"""Run configs (TOML) and ablation suites."""

from __future__ import annotations

import copy
import tomllib
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path
from typing import Any

from .paths import PROMPTS_DIR
from .tools import ALL_TOOLS


@dataclass
class ModelConfig:
    provider: str = "heuristic"  # heuristic | anthropic | openai | ollama | gemini | groq | openrouter
    name: str = "tests+lint"
    max_tokens: int = 4096
    temperature: float | None = 0.0
    effort: str | None = None  # Anthropic only
    base_url: str | None = None
    api_key_env: str | None = None
    requests_per_minute: float | None = None


@dataclass
class AgentSettings:
    prompt: str = "v2"
    tools: list[str] = field(default_factory=lambda: list(ALL_TOOLS))
    max_steps: int = 25
    stop_on_report: bool = True
    max_total_tokens: int = 400_000
    max_seconds: float = 900.0


@dataclass
class EvalSettings:
    cases: str | list[str] = "all"
    repeats: int = 1
    sandbox: str = "auto"  # auto | docker | local
    test_timeout: float = 60.0
    max_dollars: float = 1.0  # hard stop for a single run
    line_tolerance: int = 1
    max_span: int = 15


@dataclass
class RunConfig:
    name: str
    model: ModelConfig = field(default_factory=ModelConfig)
    agent: AgentSettings = field(default_factory=AgentSettings)
    eval: EvalSettings = field(default_factory=EvalSettings)

    def to_dict(self) -> dict:
        return asdict(self)


_SECTIONS = {"model": ModelConfig, "agent": AgentSettings, "eval": EvalSettings}


def _build(cls, data: dict, where: str):
    known = {f.name for f in fields(cls)}
    unknown = set(data) - known
    if unknown:
        raise ValueError(f"{where}: unknown keys {', '.join(sorted(unknown))}")
    return cls(**data)


def config_from_dict(data: dict) -> RunConfig:
    data = copy.deepcopy(data)
    if "name" not in data:
        raise ValueError("config needs a name")
    unknown = set(data) - {"name", *_SECTIONS}
    if unknown:
        raise ValueError(f"unknown top-level keys: {', '.join(sorted(unknown))}")
    sections = {key: _build(cls, data.get(key, {}), key) for key, cls in _SECTIONS.items()}
    cfg = RunConfig(name=data["name"], **sections)
    bad = set(cfg.agent.tools) - set(ALL_TOOLS)
    if bad:
        raise ValueError(f"agent.tools: unknown tools {', '.join(sorted(bad))}")
    if "report_bug" not in cfg.agent.tools:
        raise ValueError("agent.tools must include report_bug, otherwise nothing can be scored")
    return cfg


def load_config(path: str | Path) -> RunConfig:
    path = Path(path)
    return config_from_dict(tomllib.loads(path.read_text(encoding="utf-8")))


def with_overrides(cfg: RunConfig, overrides: dict[str, Any], name: str | None = None) -> RunConfig:
    """Return a copy with dotted-key overrides applied, e.g. {"agent.max_steps": 10}."""
    data = cfg.to_dict()
    for dotted, value in overrides.items():
        section, _, key = dotted.partition(".")
        if section not in _SECTIONS or not key:
            raise ValueError(f"bad override key {dotted!r}; use section.key, e.g. agent.max_steps")
        data[section][key] = value
    if name:
        data["name"] = name
    return config_from_dict(data)


@dataclass
class Suite:
    name: str
    variants: list[RunConfig]


def load_suite(path: str | Path) -> Suite:
    """An ablation suite: a base config plus named variants that override it."""
    path = Path(path)
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    base = load_config((path.parent / data["base"]).resolve())
    variants = []
    for variant in data.get("variant", []):
        run_name = f"{data['name']}/{variant['name']}"
        variants.append(with_overrides(base, variant.get("set", {}), name=run_name))
    if not variants:
        variants.append(replace(base, name=f"{data['name']}/{base.name}"))
    return Suite(data["name"], variants)


def load_prompt(version: str) -> str:
    path = PROMPTS_DIR / f"{version}.md"
    if not path.exists():
        raise FileNotFoundError(f"no prompt {version!r} in {PROMPTS_DIR}")
    return path.read_text(encoding="utf-8").strip()
