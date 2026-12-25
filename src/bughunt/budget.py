"""Estimate tokens and dollars before a run, so nothing gets spent by surprise.

With no history the estimate assumes a 12-step review where every step
re-sends the whole conversation, and ignores prompt caching. That makes it
an upper bound. Once a config has run, the measured averages are used
instead.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from .config import RunConfig, load_prompt
from .llm.base import Usage
from .llm.pricing import price_for
from .paths import RESULTS_DIR
from .tools import SPECS

TYPICAL_STEPS = 12
RESULT_TOKENS = 900  # average tool result
OUTPUT_TOKENS = 250  # average model turn (text + tool call)
TASK_TOKENS = 120


@dataclass
class Estimate:
    case_runs: int
    input_tokens: int
    output_tokens: int
    dollars: float | None
    basis: str

    def describe(self) -> str:
        cost = "unknown (no price for this model in configs/pricing.toml)" if self.dollars is None else f"${self.dollars:.2f}"
        return (
            f"{self.case_runs} case runs, ~{self.input_tokens:,} input + ~{self.output_tokens:,} output tokens, "
            f"estimated cost {cost} [{self.basis}]"
        )


def _fixed_tokens(cfg: RunConfig) -> int:
    schema_chars = len(json.dumps([asdict(SPECS[t]) for t in cfg.agent.tools]))
    return (len(load_prompt(cfg.agent.prompt)) + schema_chars) // 4 + TASK_TOKENS


def per_case_guess(cfg: RunConfig) -> tuple[int, int]:
    steps = min(cfg.agent.max_steps, TYPICAL_STEPS)
    fixed = _fixed_tokens(cfg)
    growth = RESULT_TOKENS + OUTPUT_TOKENS
    input_tokens = steps * fixed + growth * steps * (steps - 1) // 2
    return input_tokens, steps * OUTPUT_TOKENS


def measured_per_case(cfg: RunConfig, results_dir: Path = RESULTS_DIR) -> tuple[int, int] | None:
    """Mean tokens per case from earlier runs with the same model, prompt and tools."""
    totals_in, totals_out, n = 0, 0, 0
    for config_file in results_dir.glob("**/config.json"):
        try:
            other = json.loads(config_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        same = (
            other["model"]["provider"] == cfg.model.provider
            and other["model"]["name"] == cfg.model.name
            and other["agent"]["prompt"] == cfg.agent.prompt
            and sorted(other["agent"]["tools"]) == sorted(cfg.agent.tools)
        )
        if not same:
            continue
        for case_file in config_file.parent.glob("repeat-*/cases/*.json"):
            usage = Usage.from_dict(json.loads(case_file.read_text(encoding="utf-8"))["usage"])
            totals_in += usage.total_input
            totals_out += usage.output_tokens
            n += 1
    if n == 0:
        return None
    return totals_in // n, totals_out // n


def estimate(cfg: RunConfig, n_cases: int, results_dir: Path = RESULTS_DIR) -> Estimate:
    runs = n_cases * cfg.eval.repeats
    if cfg.model.provider == "heuristic":
        return Estimate(runs, 0, 0, 0.0, "offline baseline, no model calls")
    measured = measured_per_case(cfg, results_dir)
    if measured:
        per_in, per_out = measured
        basis = "measured averages from earlier runs"
    else:
        per_in, per_out = per_case_guess(cfg)
        basis = f"rough guess: {min(cfg.agent.max_steps, TYPICAL_STEPS)} steps/case, no prompt caching"
    usage = Usage(input_tokens=per_in * runs, output_tokens=per_out * runs)
    price = price_for(cfg.model.provider, cfg.model.name)
    dollars = price.cost(usage) if price else None
    return Estimate(runs, usage.input_tokens, usage.output_tokens, dollars, basis)
