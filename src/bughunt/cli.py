"""Command line: `bughunt --help`."""

from __future__ import annotations

import json
import os
import shlex
import sys
from pathlib import Path

import typer
from dotenv import load_dotenv

from . import budget
from . import report as report_mod
from .agent import ReviewAgent, build_task
from .cases import load_cases, select_cases, validate_cases
from .config import RunConfig, load_config, load_prompt, load_suite
from .injector import case_diff, cleanup, materialize
from .llm import make_model
from .llm.cache import CachedModel, ResponseCache
from .paths import CACHE_DIR, CONFIGS_DIR, REPORTS_DIR, RESULTS_DIR, ROOT
from .runner import BudgetExceeded, CaseResult, run_eval
from .sandbox import build_images, docker_available, docker_images_present, make_sandbox
from .scoring import score_case
from .tools import ToolBox
from .trace import TraceWriter

app = typer.Typer(
    help="BugHunt Bench: planted bugs, a code-review agent, and the harness that scores it.",
    no_args_is_help=True,
    add_completion=False,
)
cases_app = typer.Typer(help="Look at the benchmark cases.", no_args_is_help=True)
bench_app = typer.Typer(help="Check the benchmark itself.", no_args_is_help=True)
sandbox_app = typer.Typer(help="Docker sandbox helpers.", no_args_is_help=True)
app.add_typer(cases_app, name="cases")
app.add_typer(bench_app, name="bench")
app.add_typer(sandbox_app, name="sandbox")

LEDGER = CACHE_DIR / "spend.json"


def _command() -> str:
    return "bughunt " + " ".join(shlex.quote(a) for a in sys.argv[1:])


@app.callback()
def _setup() -> None:
    load_dotenv(ROOT / ".env")


# --- budget guard ---------------------------------------------------------------


def _project_budget() -> float:
    return float(os.environ.get("BUGHUNT_BUDGET_USD", "0"))


def _spent_so_far() -> float:
    if not LEDGER.exists():
        return 0.0
    return float(json.loads(LEDGER.read_text(encoding="utf-8")).get("spent_usd", 0.0))


def _record_spend(amount: float) -> None:
    if amount <= 0:
        return
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    LEDGER.write_text(json.dumps({"spent_usd": round(_spent_so_far() + amount, 6)}), encoding="utf-8")


def _confirm_spend(configs: list[RunConfig], n_cases: int, yes: bool, allow_unpriced: bool) -> None:
    total = 0.0
    unknown = False
    typer.echo("Estimate before running:")
    for cfg in configs:
        est = budget.estimate(cfg, n_cases)
        typer.echo(f"  {cfg.name}: {est.describe()}")
        if est.dollars is None:
            unknown = True
        else:
            total += est.dollars
    if unknown and not allow_unpriced:
        typer.echo("Refusing to run a model with no price. Add it to configs/pricing.toml or pass --allow-unpriced.")
        raise typer.Exit(2)
    if total == 0:
        typer.echo("  total: $0 (free providers or cached), no confirmation needed.")
        return
    spent, cap = _spent_so_far(), _project_budget()
    typer.echo(f"  total: up to ${total:.2f}. Project spend so far ${spent:.2f} of a ${cap:.2f} budget (BUGHUNT_BUDGET_USD).")
    if spent + total > cap:
        typer.echo("That would go over the project budget. Raise BUGHUNT_BUDGET_USD in .env if you really mean it.")
        raise typer.Exit(2)
    if not yes:
        typer.confirm("Go ahead?", abort=True)


def _progress(result: CaseResult) -> None:
    label = "clean" if result.is_clean else ("CAUGHT" if result.score["caught"] else "missed")
    flags = f"{result.score['n_findings']} finding(s)"
    extra = f"  error: {result.error}" if result.error else ""
    typer.echo(f"  {result.case_id:<12} {label:<7} {flags:<13} {result.steps:>2} steps  {result.seconds:6.1f}s{extra}")


def _print_summary(summary: dict) -> None:
    def p(v):
        return "n/a" if v is None else f"{v * 100:.0f}%"

    typer.echo(
        f"  -> caught {summary['caught']}/{summary['bug_cases']} (recall {p(summary['recall'])}), "
        f"precision {p(summary['precision'])}, clean flagged {summary['clean_flagged']}/{summary['clean_cases']}, "
        f"wrong findings {summary['false_findings']}, spent ${summary['spent_dollars']:.4f}"
    )


# --- cases ----------------------------------------------------------------------


@cases_app.command("list")
def cases_list(repo: str = typer.Option(None, help="Only this target repo.")) -> None:
    """List every case with its ground truth."""
    for case in load_cases():
        if repo and case.repo != repo:
            continue
        where = f"{case.file}:{case.lines[0]}-{case.lines[1]}" if case.lines else "-"
        tests = {True: "tests catch", False: "tests miss", None: ""}[case.caught_by_tests]
        typer.echo(f"{case.id:<12} {case.repo:<10} {case.bug_type:<19} {where:<28} {tests}")


@cases_app.command("show")
def cases_show(case_id: str) -> None:
    """Show one case and the planted diff."""
    (case,) = select_cases(load_cases(), [case_id])
    typer.echo(f"{case.id} [{case.repo}, {case.language}] {case.bug_type}")
    typer.echo(case.description)
    if case.lines:
        typer.echo(f"ground truth: {case.file} lines {case.lines[0]}-{case.lines[1]}; caught by tests: {case.caught_by_tests}")
    diff = case_diff(case)
    if diff:
        typer.echo("\n" + diff)


# --- bench ----------------------------------------------------------------------


@bench_app.command("verify")
def bench_verify(sandbox: str = typer.Option("local", help="local | docker | auto")) -> None:
    """Check the catalog and that `caught_by_tests` matches what the tests really do."""
    cases = load_cases()
    problems = validate_cases(cases)
    box = make_sandbox(sandbox)
    for case in cases:
        workdir = materialize(case)
        try:
            run = box.run_tests(workdir, case.language)
        finally:
            cleanup(workdir)
        fails = not run.ok
        status = f"{run.failed} failed / {run.passed} passed"
        if case.is_clean and fails:
            problems.append(f"{case.id}: clean case but tests fail ({status})")
        elif not case.is_clean and fails != case.caught_by_tests:
            problems.append(f"{case.id}: caught_by_tests={case.caught_by_tests} but tests {'fail' if fails else 'pass'}")
        typer.echo(f"  {case.id:<12} {status}")
    bugs = [c for c in cases if not c.is_clean]
    typer.echo(f"{len(bugs)} bug cases ({sum(bool(c.caught_by_tests) for c in bugs)} caught by tests), "
               f"{len(cases) - len(bugs)} clean cases, sandbox: {box.name}")
    if problems:
        typer.echo("Problems:\n  " + "\n  ".join(problems))
        raise typer.Exit(1)
    typer.echo("Catalog OK.")


# --- running --------------------------------------------------------------------


@app.command()
def run(
    case_id: str,
    config: Path = typer.Option(CONFIGS_DIR / "baseline.toml", help="Run config (TOML)."),
    show_results: bool = typer.Option(False, "--show-results", help="Print full tool results in the trace."),
) -> None:
    """Review a single case and print the trace and the verdict."""
    cfg = load_config(config)
    (case,) = select_cases(load_cases(), [case_id])
    est = budget.estimate(cfg, 1)
    typer.echo(f"{cfg.name} on {case.id}: {est.describe()}")
    sandbox = make_sandbox(cfg.eval.sandbox, cfg.eval.test_timeout) if "run_tests" in cfg.agent.tools else None
    workdir = materialize(case)
    try:
        toolbox = ToolBox(workdir, case.language, sandbox, enabled=cfg.agent.tools)
        model = make_model(cfg.model)
        if cfg.model.provider not in ("heuristic", "scripted"):
            model = CachedModel(model, ResponseCache(CACHE_DIR / "llm"))
        trace = TraceWriter(CACHE_DIR / "single" / f"{case.id}.jsonl")
        result = ReviewAgent(model, toolbox, load_prompt(cfg.agent.prompt), cfg.agent, trace).run(
            build_task(case.repo, case.language, cfg.agent.tools)
        )
        trace.close()
    finally:
        cleanup(workdir)

    for event in trace.events:
        if event["type"] == "model":
            calls = ", ".join(c["name"] for c in event["tool_calls"]) or "-"
            text = f"  \"{event['text'][:120]}\"" if event["text"] else ""
            typer.echo(f"[step {event['step']}] model ({event['input_tokens']} in / {event['output_tokens']} out) -> {calls}{text}")
        elif event["type"] == "tool":
            flag = " ERROR" if event["is_error"] else ""
            typer.echo(f"    {event['tool']}({json.dumps(event['arguments'])[:100]}) -> {event['result_chars']} chars{flag}")
            if show_results:
                typer.echo("      " + event["result"].replace("\n", "\n      "))
        else:
            typer.echo(f"    note: {event}")

    findings = [f.to_dict() for f in result.findings]
    score = score_case(case, findings, cfg.eval.line_tolerance, cfg.eval.max_span)
    typer.echo(f"\nstopped: {result.stop_reason} after {result.steps} steps, {result.seconds:.1f}s, "
               f"{result.usage.total} tokens")
    for f, label in zip(findings, score.labels, strict=True):
        typer.echo(f"  [{label}] {f['file']}:{f['start_line']}-{f['end_line']} ({f['confidence']:.2f}) {f['explanation'][:150]}")
    if case.is_clean:
        typer.echo("verdict: clean case, " + ("FALSE ALARM" if score.false_alarm else "correctly quiet"))
    else:
        typer.echo(f"verdict: {'CAUGHT' if score.caught else 'MISSED'} (truth: {case.file}:{case.lines[0]}-{case.lines[1]})")


@app.command()
def estimate(path: Path = typer.Argument(..., help="A run config or an ablation suite.")) -> None:
    """Print the token and dollar estimate without running anything."""
    configs = _configs_from(path)
    n_cases = len(select_cases(load_cases(), configs[0].eval.cases))
    for cfg in configs:
        typer.echo(f"{cfg.name}: {budget.estimate(cfg, n_cases).describe()}")


def _configs_from(path: Path) -> list[RunConfig]:
    import tomllib

    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return load_suite(path).variants if "variant" in data or "base" in data else [load_config(path)]


def _run_configs(configs: list[RunConfig], cases_spec: str | None, yes: bool, fresh: bool, allow_unpriced: bool, out: Path) -> None:
    cases = select_cases(load_cases(), cases_spec or configs[0].eval.cases)
    _confirm_spend(configs, len(cases), yes, allow_unpriced)
    for cfg in configs:
        typer.echo(f"\n== {cfg.name} ({cfg.model.provider}/{cfg.model.name}, prompt {cfg.agent.prompt}, "
                   f"{len(cfg.agent.tools)} tools, {cfg.agent.max_steps} steps, {cfg.eval.repeats} repeat(s))")
        try:
            summaries = run_eval(cfg, cases, out_dir=out, fresh=fresh, command=_command(), progress=_progress)
        except BudgetExceeded as exc:
            typer.echo(f"Stopped: {exc}")
            raise typer.Exit(3) from None
        for summary in summaries:
            _record_spend(summary["spent_dollars"])
            _print_summary(summary)


@app.command("eval")
def eval_cmd(
    config: Path,
    cases: str = typer.Option(None, help='"all", a repo, "bugs", "clean" or comma-separated ids.'),
    repeats: int = typer.Option(None, help="Override eval.repeats."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the spend confirmation."),
    fresh: bool = typer.Option(False, help="Re-run cases that already have results."),
    allow_unpriced: bool = typer.Option(False, help="Run models that have no entry in pricing.toml."),
    out: Path = typer.Option(RESULTS_DIR, help="Where results go."),
) -> None:
    """Run one config over the benchmark."""
    cfg = load_config(config)
    if repeats:
        cfg.eval.repeats = repeats
    _run_configs([cfg], cases, yes, fresh, allow_unpriced, out)


@app.command()
def ablate(
    suite: Path,
    only: str = typer.Option(None, help="Comma-separated variant names to run."),
    yes: bool = typer.Option(False, "--yes", "-y"),
    fresh: bool = typer.Option(False),
    allow_unpriced: bool = typer.Option(False),
    out: Path = typer.Option(RESULTS_DIR),
) -> None:
    """Run every variant of an ablation suite on the same cases."""
    variants = load_suite(suite).variants
    if only:
        wanted = {name.strip() for name in only.split(",")}
        variants = [v for v in variants if v.name.split("/", 1)[-1] in wanted]
    _run_configs(variants, None, yes, fresh, allow_unpriced, out)


@app.command()
def report(
    results: Path = typer.Option(RESULTS_DIR),
    out: Path = typer.Option(REPORTS_DIR),
) -> None:
    """Build RESULTS.md, CSVs and charts from everything under results/."""
    for path in report_mod.write_report(results, out):
        typer.echo(f"wrote {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")


# --- sandbox --------------------------------------------------------------------


@sandbox_app.command("build")
def sandbox_build() -> None:
    """Build the Docker images used to run target tests."""
    if not docker_available():
        typer.echo("Docker isn't available (`docker info` failed).")
        raise typer.Exit(1)
    build_images()


@sandbox_app.command("check")
def sandbox_check() -> None:
    """Say which sandbox `auto` would pick."""
    if docker_available() and docker_images_present():
        typer.echo("docker: available, images built. `auto` uses Docker.")
    elif docker_available():
        typer.echo("docker: available but images missing; run `bughunt sandbox build`. `auto` uses local for now.")
    else:
        typer.echo("docker: not available. `auto` uses the local sandbox (subprocess, scrubbed env, timeout).")


def main() -> None:  # pragma: no cover
    app()


if __name__ == "__main__":  # pragma: no cover
    main()
