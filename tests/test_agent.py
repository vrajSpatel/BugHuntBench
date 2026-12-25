from bughunt.agent import ReviewAgent, build_task
from bughunt.config import AgentSettings
from bughunt.llm.base import ModelTurn, ToolCall, Usage
from bughunt.llm.scripted import ScriptedModel, final_turn, tool_turn
from bughunt.tools import ToolBox
from bughunt.trace import TraceWriter

REPORT = ("report_bug", {"file": "pkg/core.py", "start_line": 6, "end_line": 6, "explanation": "floor division", "confidence": 0.9})


def make_agent(tiny_repo, fake_sandbox, turns, **settings):
    model = ScriptedModel(turns)
    box = ToolBox(tiny_repo, "python", fake_sandbox)
    trace = TraceWriter()
    agent = ReviewAgent(model, box, "system prompt", AgentSettings(**settings), trace)
    return agent, model, trace


def test_loop_runs_tools_and_stops_after_report(tiny_repo, fake_sandbox):
    agent, model, trace = make_agent(
        tiny_repo, fake_sandbox,
        [tool_turn(("list_files", {})), tool_turn(("run_tests", {}), ("read_file", {"path": "pkg/core.py"})), tool_turn(REPORT)],
    )
    result = agent.run("review it")
    assert result.stop_reason == "reported"
    assert result.steps == 3
    assert [f.file for f in result.findings] == ["pkg/core.py"]
    assert result.tool_calls == 4
    assert result.usage == Usage(input_tokens=300, output_tokens=60)
    # the model saw each tool result before its next turn
    second_request = model.requests[1]["messages"]
    assert second_request[-1]["role"] == "tool" and "core.py" in second_request[-1]["content"]
    assert [e["type"] for e in trace.events].count("tool") == 4


def test_can_keep_going_after_a_report(tiny_repo, fake_sandbox):
    agent, _, _ = make_agent(tiny_repo, fake_sandbox, [tool_turn(REPORT), final_turn("one bug")], stop_on_report=False)
    result = agent.run("review it")
    assert result.stop_reason == "finished" and result.final_text == "one bug"


def test_no_tool_call_means_done(tiny_repo, fake_sandbox):
    agent, _, _ = make_agent(tiny_repo, fake_sandbox, [final_turn("looks fine")])
    result = agent.run("review it")
    assert result.stop_reason == "finished" and result.findings == []


def test_step_limit(tiny_repo, fake_sandbox):
    turns = [tool_turn(("list_files", {})) for _ in range(10)]
    agent, model, _ = make_agent(tiny_repo, fake_sandbox, turns, max_steps=3)
    result = agent.run("review it")
    assert result.stop_reason == "step_limit" and result.steps == 3
    assert len(model.requests) == 3


def test_token_budget(tiny_repo, fake_sandbox):
    turns = [tool_turn(("list_files", {}), tokens=(5000, 100)) for _ in range(5)]
    agent, _, _ = make_agent(tiny_repo, fake_sandbox, turns, max_total_tokens=8000)
    assert agent.run("review it").stop_reason == "token_budget"


def test_bad_tool_calls_go_back_to_the_model_as_errors(tiny_repo, fake_sandbox):
    broken = ModelTurn("", [ToolCall("c1", "read_file", {}, parse_error="arguments were not valid JSON")], Usage(1, 1), "tool_use")
    agent, model, _ = make_agent(tiny_repo, fake_sandbox, [broken, tool_turn(("delete_repo", {})), final_turn()])
    result = agent.run("review it")
    msgs = model.requests[2]["messages"]
    errors = [m for m in msgs if m["role"] == "tool"]
    assert all(m["is_error"] for m in errors)
    assert "valid JSON" in errors[0]["content"] and "unknown tool" in errors[1]["content"]
    assert result.stop_reason == "finished"


def test_model_exceptions_end_the_run_cleanly(tiny_repo, fake_sandbox):
    class Boom(ScriptedModel):
        def complete(self, system, messages, tools):
            raise ConnectionError("network down")

    box = ToolBox(tiny_repo, "python", fake_sandbox)
    result = ReviewAgent(Boom([]), box, "sys", AgentSettings()).run("review it")
    assert result.stop_reason == "error" and "network down" in result.error


def test_cached_turns_are_not_counted_as_fresh_spend(tiny_repo, fake_sandbox):
    cached = tool_turn(("list_files", {}))
    cached.cached = True
    agent, _, _ = make_agent(tiny_repo, fake_sandbox, [cached, final_turn()])
    result = agent.run("review it")
    assert result.usage.total == 240 and result.fresh_usage.total == 120


def test_build_task_only_mentions_tests_when_available():
    assert "run_tests" in build_task("inventory", "python", ["run_tests", "report_bug"])
    assert "run_tests" not in build_task("inventory", "python", ["read_file", "report_bug"])
