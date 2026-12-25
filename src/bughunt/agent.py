"""The review agent: a plain tool-calling loop, no framework.

    task -> model -> tool calls -> results -> model -> ... -> report_bug / done

Stops when the model answers without calling a tool, after it reports a bug
(if stop_on_report), or when it hits the step, token or time limit. A "step"
is one model call; a step can contain several tool calls.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass, field

from .config import AgentSettings
from .llm.base import ChatModel, Usage
from .tools import Finding, ToolBox, ToolResult
from .trace import TraceWriter


@dataclass
class AgentResult:
    findings: list[Finding]
    steps: int
    stop_reason: str  # finished | reported | step_limit | token_budget | time_limit | error
    usage: Usage
    fresh_usage: Usage  # excludes responses served from the cache
    seconds: float
    tool_calls: int
    final_text: str = ""
    error: str | None = None
    messages: list[dict] = field(default_factory=list)


def build_task(repo: str, language: str, tools: Sequence[str]) -> str:
    lines = [
        f"Review the `{repo}` repository ({language}) for bugs that would cause wrong behaviour in production.",
        "Use the tools to explore the code.",
    ]
    if "run_tests" in tools:
        lines.append("You can run its test suite with run_tests.")
    lines.append(
        "Report each real bug with report_bug (file, the exact line range, explanation, confidence). "
        "When you are done, reply with a one-line summary. If you find no bug, say so instead of guessing."
    )
    return "\n".join(lines)


class ReviewAgent:
    def __init__(
        self,
        model: ChatModel,
        toolbox: ToolBox,
        system_prompt: str,
        settings: AgentSettings,
        trace: TraceWriter | None = None,
    ):
        self.model = model
        self.toolbox = toolbox
        self.system_prompt = system_prompt
        self.settings = settings
        self.trace = trace or TraceWriter()

    def run(self, task: str) -> AgentResult:
        s = self.settings
        messages: list[dict] = [{"role": "user", "content": task}]
        usage, fresh = Usage(), Usage()
        started = time.perf_counter()
        stop, final_text, error = "step_limit", "", None
        step = 0

        while step < s.max_steps:
            step += 1
            t0 = time.perf_counter()
            try:
                turn = self.model.complete(self.system_prompt, messages, self.toolbox.specs)
            except Exception as exc:  # network, auth, rate limits after retries...
                stop, error = "error", f"{type(exc).__name__}: {exc}"
                self.trace.note(step=step, error=error)
                break
            usage += turn.usage
            if not turn.cached:
                fresh += turn.usage
            self.trace.model_step(step, turn, time.perf_counter() - t0)
            messages.append(turn.to_message())

            if not turn.tool_calls:
                stop, final_text = "finished", turn.text
                break

            reported = False
            for call in turn.tool_calls:
                t1 = time.perf_counter()
                if call.parse_error:
                    result = ToolResult(f"Error: {call.parse_error}. Send the arguments as a JSON object.", True)
                else:
                    result = self.toolbox.execute(call.name, call.arguments)
                self.trace.tool_step(step, call, result, time.perf_counter() - t1)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "name": call.name,
                        "content": result.content,
                        "is_error": result.is_error,
                    }
                )
                reported = reported or (call.name == "report_bug" and not result.is_error)

            if s.stop_on_report and reported:
                stop = "reported"
                break
            if usage.total >= s.max_total_tokens:
                stop = "token_budget"
                break
            if time.perf_counter() - started >= s.max_seconds:
                stop = "time_limit"
                break

        return AgentResult(
            findings=list(self.toolbox.findings),
            steps=step,
            stop_reason=stop,
            usage=usage,
            fresh_usage=fresh,
            seconds=time.perf_counter() - started,
            tool_calls=self.toolbox.calls,
            final_text=final_text,
            error=error,
            messages=messages,
        )
