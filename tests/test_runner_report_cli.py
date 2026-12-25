import json

import pytest
from typer.testing import CliRunner

from bughunt import cli
from bughunt.cases import select_cases
from bughunt.config import RunConfig, config_from_dict
from bughunt.llm.scripted import ScriptedModel, final_turn, tool_turn
from bughunt.report import write_report
from bughunt.runner import BudgetExceeded, run_eval

runner = CliRunner()


def baseline(name="t") -> RunConfig:
    return config_from_dict({"name": name, "eval": {"sandbox": "local"}})


def test_run_eval_writes_results_and_resumes(all_cases, tmp_path):
    cases = select_cases(all_cases, ["inv-15", "clean-js-1"])
    (summary,) = run_eval(baseline(), cases, out_dir=tmp_path)
    run_dir = tmp_path / "t"
    assert (run_dir / "config.json").exists()
    assert sorted(p.name for p in (run_dir / "repeat-0" / "cases").iterdir()) == ["clean-js-1.json", "inv-15.json"]
    assert (run_dir / "repeat-0" / "traces" / "inv-15.jsonl").exists()
    assert summary["caught"] == 1 and summary["clean_flagged"] == 0 and summary["total_dollars"] == 0
    assert summary["by_type"] == {"wrong-http-status": {"cases": 1, "caught": 1}}

    # a second run finds the saved cases and doesn't redo them
    stamp = (run_dir / "repeat-0" / "cases" / "inv-15.json").stat().st_mtime_ns
    run_eval(baseline(), cases, out_dir=tmp_path)
    assert (run_dir / "repeat-0" / "cases" / "inv-15.json").stat().st_mtime_ns == stamp


def test_dollars_come_from_the_configured_model_price(all_cases, tmp_path):
    cfg = config_from_dict({
        "name": "priced",
        "model": {"provider": "anthropic", "name": "claude-sonnet-5-5"},
        "agent": {"tools": ["read_file", "report_bug"]},
    })
    def script():
        return ScriptedModel([tool_turn(("read_file", {"path": "src/money.js"}), tokens=(100_000, 10_000)), final_turn(tokens=(0, 0))])

    (summary,) = run_eval(cfg, select_cases(all_cases, ["js-13"]), out_dir=tmp_path, model_factory=script)
    # 100k input at $2/M + 10k output at $10/M
    assert summary["total_dollars"] == pytest.approx(0.30)


def test_budget_cap_stops_the_run(all_cases, tmp_path):
    cfg = config_from_dict({
        "name": "capped",
        "model": {"provider": "anthropic", "name": "claude-sonnet-5-5"},
        "agent": {"tools": ["read_file", "report_bug"]},
        "eval": {"max_dollars": 0.10},
    })
    def script():
        return ScriptedModel([tool_turn(("read_file", {"path": "src/money.js"}), tokens=(100_000, 0)), final_turn(tokens=(0, 0))])

    with pytest.raises(BudgetExceeded):
        run_eval(cfg, select_cases(all_cases, ["js-01", "js-02", "js-03"]), out_dir=tmp_path, model_factory=script)
    assert len(list((tmp_path / "capped" / "repeat-0" / "cases").iterdir())) == 1


def test_report_from_results(all_cases, tmp_path):
    results = tmp_path / "results"
    run_eval(baseline("baseline/a"), select_cases(all_cases, ["inv-01", "inv-12", "clean-inv-1"]), out_dir=results)
    written = write_report(results, tmp_path / "reports")
    names = {p.name for p in written}
    assert {"RESULTS.md", "runs.csv", "cases.csv", "charts.html", "recall_by_run.png"} <= names
    text = (tmp_path / "reports" / "RESULTS.md").read_text(encoding="utf-8")
    assert "| baseline/a |" in text and "Why bugs were missed" in text


def test_cli_cases_list_and_show():
    listing = runner.invoke(cli.app, ["cases", "list"])
    assert listing.exit_code == 0 and len(listing.stdout.strip().splitlines()) == 35
    shown = runner.invoke(cli.app, ["cases", "show", "inv-15"])
    assert "wrong-http-status" in shown.stdout and "+        return Response(200" in shown.stdout


def test_cli_estimate_suite():
    result = runner.invoke(cli.app, ["estimate", str(cli.CONFIGS_DIR / "suites" / "llm-anthropic.toml")])
    assert result.exit_code == 0
    assert result.stdout.count("estimated cost $") == 6


def test_cli_refuses_paid_runs_over_the_project_budget(tmp_path, monkeypatch):
    monkeypatch.setenv("BUGHUNT_BUDGET_USD", "0")
    monkeypatch.setattr(cli, "LEDGER", tmp_path / "spend.json")
    result = runner.invoke(cli.app, ["eval", str(cli.CONFIGS_DIR / "anthropic.toml"), "--out", str(tmp_path), "--yes"])
    assert result.exit_code == 2 and "over the project budget" in result.stdout
    assert not (tmp_path / "claude-haiku").exists()


def test_cli_eval_and_run_with_the_baseline(tmp_path):
    cfg = tmp_path / "b.toml"
    cfg.write_text('name = "cli"\n[eval]\nsandbox = "local"\n', encoding="utf-8")
    result = runner.invoke(cli.app, ["eval", str(cfg), "--cases", "inv-09", "--out", str(tmp_path / "out")])
    assert result.exit_code == 0, result.stdout
    assert "CAUGHT" in result.stdout and "no confirmation needed" in result.stdout
    data = json.loads((tmp_path / "out" / "cli" / "repeat-0" / "summary.json").read_text(encoding="utf-8"))
    assert data["command"].startswith("bughunt")

    single = runner.invoke(cli.app, ["run", "js-01", "--config", str(cfg)])
    assert single.exit_code == 0 and "verdict: CAUGHT" in single.stdout
