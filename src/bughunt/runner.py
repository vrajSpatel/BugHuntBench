"""Run a config over the benchmark and write everything to disk.

Layout of one run:

    results/<run name>/config.json
    results/<run name>/repeat-<k>/cases/<case id>.json
    results/<run name>/repeat-<k>/traces/<case id>.jsonl
    results/<run name>/repeat-<k>/summary.json

Finished cases are skipped when a run is restarted, so an interrupted eval
picks up where it stopped.
"""

from __future__ import annotations

import json
import logging
import statistics
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, fields
from datetime import date
from pathlib import Path

from .agent import ReviewAgent, build_task
from .cases import Case
from .config import RunConfig, load_prompt
from .injector import cleanup, materialize
from .llm import make_model
from .llm.base import ChatModel, Usage
from .llm.cache import CachedModel, ResponseCache
from .llm.pricing import price_for
from .paths import CACHE_DIR, RESULTS_DIR
from .sandbox import Sandbox, make_sandbox
from .scoring import CaseScore, score_case, summarize
from .tools import ToolBox
from .trace import TraceWriter

log = logging.getLogger(__name__)
UNCACHED_PROVIDERS = {"heuristic", "scripted"}


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class CaseResult:
    case_id: str
    repo: str
    bug_type: str
    is_clean: bool
    caught_by_tests: bool | None
    repeat: int
    findings: list[dict]
    score: dict
    usage: dict
    fresh_usage: dict
    dollars: float | None  # what this review costs at list price
    spent_dollars: float | None  # what this run actually paid (cache hits are free)
    seconds: float
    steps: int
    tool_calls: int
    stop_reason: str
    error: str | None
    sandbox: str | None
    final_text: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> CaseResult:
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})

    @property
    def case_score(self) -> CaseScore:
        known = {f.name for f in fields(CaseScore)}
        return CaseScore(**{k: v for k, v in self.score.items() if k in known})


def run_case(
    case: Case,
    cfg: RunConfig,
    *,
    sandbox: Sandbox | None,
    cache: ResponseCache | None = None,
    repeat: int = 0,
    trace_path: Path | None = None,
    model: ChatModel | None = None,
) -> CaseResult:
    workdir = materialize(case)
    try:
        toolbox = ToolBox(
            workdir,
            case.language,
            sandbox if "run_tests" in cfg.agent.tools else None,
            enabled=cfg.agent.tools,
        )
        chat = model or make_model(cfg.model)
        if cache is not None and chat.provider not in UNCACHED_PROVIDERS:
            chat = CachedModel(chat, cache, sample=repeat)
        with TraceWriter(trace_path) as trace:
            agent = ReviewAgent(chat, toolbox, load_prompt(cfg.agent.prompt), cfg.agent, trace)
            result = agent.run(build_task(case.repo, case.language, cfg.agent.tools))
    finally:
        cleanup(workdir)

    findings = [f.to_dict() for f in result.findings]
    score = score_case(case, findings, cfg.eval.line_tolerance, cfg.eval.max_span)
    price = price_for(cfg.model.provider, cfg.model.name)
    return CaseResult(
        case_id=case.id,
        repo=case.repo,
        bug_type=case.bug_type,
        is_clean=case.is_clean,
        caught_by_tests=case.caught_by_tests,
        repeat=repeat,
        findings=findings,
        score=score.to_dict(),
        usage=result.usage.to_dict(),
        fresh_usage=result.fresh_usage.to_dict(),
        dollars=price.cost(result.usage) if price else None,
        spent_dollars=price.cost(result.fresh_usage) if price else None,
        seconds=round(result.seconds, 3),
        steps=result.steps,
        tool_calls=result.tool_calls,
        stop_reason=result.stop_reason,
        error=result.error,
        sandbox=getattr(sandbox, "name", None) if "run_tests" in cfg.agent.tools else None,
        final_text=result.final_text,
    )


def _mean(values: list[float]) -> float | None:
    return statistics.fmean(values) if values else None


def summarize_results(results: list[CaseResult]) -> dict:
    summary = summarize([r.case_score for r in results])
    usages = [Usage.from_dict(r.usage) for r in results]
    dollars = [r.dollars for r in results if r.dollars is not None]
    bugs = [r for r in results if not r.is_clean]

    by_type: dict[str, dict] = {}
    for r in bugs:
        entry = by_type.setdefault(r.bug_type, {"cases": 0, "caught": 0})
        entry["cases"] += 1
        entry["caught"] += int(r.case_score.caught)

    def recall_where(pred) -> float | None:
        group = [r for r in bugs if pred(r)]
        return sum(r.case_score.caught for r in group) / len(group) if group else None

    summary.update(
        {
            "recall_tests_catch": recall_where(lambda r: r.caught_by_tests),
            "recall_tests_miss": recall_where(lambda r: r.caught_by_tests is False),
            "mean_input_tokens": _mean([u.total_input for u in usages]),
            "mean_output_tokens": _mean([u.output_tokens for u in usages]),
            "mean_dollars": _mean(dollars) if len(dollars) == len(results) else None,
            "total_dollars": sum(dollars) if len(dollars) == len(results) else None,
            "spent_dollars": sum(r.spent_dollars or 0.0 for r in results),
            "mean_seconds": _mean([r.seconds for r in results]),
            "mean_steps": _mean([r.steps for r in results]),
            "errors": sum(r.error is not None for r in results),
            "stop_reasons": dict(Counter(r.stop_reason for r in results)),
            "by_type": by_type,
            "sandbox": next((r.sandbox for r in results if r.sandbox), None),
        }
    )
    return summary


def run_eval(
    cfg: RunConfig,
    cases: list[Case],
    *,
    out_dir: Path = RESULTS_DIR,
    fresh: bool = False,
    command: str | None = None,
    progress: Callable[[CaseResult], None] | None = None,
    model_factory: Callable[[], ChatModel] | None = None,
) -> list[dict]:
    """Run every case `cfg.eval.repeats` times. Returns one summary per repeat."""
    run_dir = out_dir / cfg.name
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "config.json").write_text(json.dumps(cfg.to_dict(), indent=2), encoding="utf-8")

    sandbox = make_sandbox(cfg.eval.sandbox, cfg.eval.test_timeout) if "run_tests" in cfg.agent.tools else None
    cache = ResponseCache(CACHE_DIR / "llm")
    spent = 0.0
    summaries = []

    for repeat in range(cfg.eval.repeats):
        rep_dir = run_dir / f"repeat-{repeat}"
        results: list[CaseResult] = []
        for case in cases:
            result_file = rep_dir / "cases" / f"{case.id}.json"
            if result_file.exists() and not fresh:
                results.append(CaseResult.from_dict(json.loads(result_file.read_text(encoding="utf-8"))))
                continue
            result = run_case(
                case,
                cfg,
                sandbox=sandbox,
                cache=cache,
                repeat=repeat,
                trace_path=rep_dir / "traces" / f"{case.id}.jsonl",
                model=model_factory() if model_factory else None,
            )
            result_file.parent.mkdir(parents=True, exist_ok=True)
            result_file.write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
            results.append(result)
            if progress:
                progress(result)
            spent += result.spent_dollars or 0.0
            if spent > cfg.eval.max_dollars:
                raise BudgetExceeded(
                    f"spent ${spent:.2f}, over the ${cfg.eval.max_dollars:.2f} limit for {cfg.name}; "
                    "finished cases are saved, rerun to resume"
                )

        summary = summarize_results(results)
        summary.update(
            {
                "run": cfg.name,
                "repeat": repeat,
                "model": f"{cfg.model.provider}/{cfg.model.name}",
                "prompt": cfg.agent.prompt,
                "tools": cfg.agent.tools,
                "max_steps": cfg.agent.max_steps,
                "date": date.today().isoformat(),
                "command": command,
            }
        )
        rep_dir.mkdir(parents=True, exist_ok=True)
        (rep_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        summaries.append(summary)
    return summaries
