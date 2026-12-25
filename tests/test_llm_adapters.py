"""Adapter tests with fake SDK clients: no network, no keys."""

import json
from types import SimpleNamespace

import pytest

from bughunt.config import ModelConfig
from bughunt.llm import make_model
from bughunt.llm.anthropic_client import AnthropicModel, from_anthropic_response, to_anthropic_messages
from bughunt.llm.base import ModelError
from bughunt.llm.heuristic import HeuristicReviewer
from bughunt.llm.openai_client import OpenAICompatModel, from_openai_response, to_openai_messages
from bughunt.tools import SPECS

HISTORY = [
    {"role": "user", "content": "review"},
    {"role": "assistant", "content": "Looking.", "tool_calls": [
        {"id": "t1", "name": "list_files", "arguments": {}},
        {"id": "t2", "name": "run_tests", "arguments": {}},
    ], "raw": None, "raw_provider": None},
    {"role": "tool", "tool_call_id": "t1", "name": "list_files", "content": "a.py (3 lines)", "is_error": False},
    {"role": "tool", "tool_call_id": "t2", "name": "run_tests", "content": "boom", "is_error": True},
]


class Block(SimpleNamespace):
    def model_dump(self, **_):
        return {k: v for k, v in vars(self).items() if v is not None}


def anthropic_response():
    return SimpleNamespace(
        content=[
            Block(type="thinking", thinking="", signature="sig"),
            Block(type="text", text="Found it."),
            Block(type="tool_use", id="tu_1", name="report_bug", input={"file": "a.py", "start_line": 1}),
        ],
        usage=SimpleNamespace(input_tokens=50, output_tokens=20, cache_read_input_tokens=1000, cache_creation_input_tokens=0),
        stop_reason="tool_use",
    )


class FakeAnthropicClient:
    def __init__(self):
        self.kwargs = None
        self.messages = self

    def create(self, **kwargs):
        self.kwargs = kwargs
        return anthropic_response()


def test_anthropic_groups_tool_results_into_one_user_message():
    out = to_anthropic_messages(HISTORY)
    assert [m["role"] for m in out] == ["user", "assistant", "user"]
    assert [b["type"] for b in out[1]["content"]] == ["text", "tool_use", "tool_use"]
    results = out[2]["content"]
    assert [r["tool_use_id"] for r in results] == ["t1", "t2"]
    assert results[1]["is_error"] is True and "is_error" not in results[0]


def test_anthropic_replays_raw_content_unchanged():
    raw = [{"type": "thinking", "thinking": "", "signature": "abc"}, {"type": "tool_use", "id": "x", "name": "n", "input": {}}]
    out = to_anthropic_messages([{"role": "assistant", "content": "", "tool_calls": [], "raw": raw, "raw_provider": "anthropic"}])
    assert out[0]["content"] == raw


def test_anthropic_response_parsing():
    turn = from_anthropic_response(anthropic_response())
    assert turn.text == "Found it."
    assert turn.tool_calls[0].name == "report_bug" and turn.tool_calls[0].arguments["file"] == "a.py"
    assert turn.usage.cache_read_tokens == 1000 and turn.usage.total_input == 1050
    assert turn.raw[0]["signature"] == "sig" and turn.raw_provider == "anthropic"


def test_anthropic_request_shape():
    client = FakeAnthropicClient()
    model = AnthropicModel("claude-haiku-5-5", effort="medium", client=client)
    model.complete("sys", HISTORY, [SPECS["read_file"]])
    kw = client.kwargs
    assert kw["model"] == "claude-haiku-5-5" and kw["system"] == "sys"
    assert kw["tools"][0]["input_schema"]["required"] == ["path"]
    assert kw["output_config"] == {"effort": "medium"}
    assert kw["cache_control"] == {"type": "ephemeral"}
    assert "temperature" not in kw  # current Claude models reject sampling params


def test_openai_message_conversion():
    out = to_openai_messages("sys", HISTORY)
    assert out[0] == {"role": "system", "content": "sys"}
    calls = out[2]["tool_calls"]
    assert calls[0]["function"] == {"name": "list_files", "arguments": "{}"}
    assert out[3] == {"role": "tool", "tool_call_id": "t1", "content": "a.py (3 lines)"}


def openai_response(arguments: str):
    tool_call = SimpleNamespace(id="c1", function=SimpleNamespace(name="read_file", arguments=arguments))
    message = SimpleNamespace(content=None, tool_calls=[tool_call])
    usage = SimpleNamespace(prompt_tokens=120, completion_tokens=30, prompt_tokens_details=SimpleNamespace(cached_tokens=100))
    return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="tool_calls")], usage=usage)


def test_openai_response_parsing_and_bad_json():
    good = from_openai_response(openai_response(json.dumps({"path": "a.py"})))
    assert good.tool_calls[0].arguments == {"path": "a.py"} and good.tool_calls[0].parse_error is None
    assert (good.usage.input_tokens, good.usage.cache_read_tokens, good.usage.output_tokens) == (20, 100, 30)
    bad = from_openai_response(openai_response('{"path": "a.py"'))
    assert bad.tool_calls[0].arguments == {} and "not valid JSON" in bad.tool_calls[0].parse_error


@pytest.mark.parametrize("provider, key", [("openai", "max_completion_tokens"), ("ollama", "max_tokens")])
def test_openai_token_limit_parameter(provider, key):
    seen = {}

    class Client:
        def __init__(self):
            self.chat = SimpleNamespace(completions=self)

        def create(self, **kwargs):
            seen.update(kwargs)
            return openai_response("{}")

    OpenAICompatModel("m", provider=provider, client=Client()).complete("sys", HISTORY[:1], [])
    assert key in seen and seen["temperature"] == 0.0


def test_missing_key_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(ModelError, match="GROQ_API_KEY"):
        OpenAICompatModel("llama", provider="groq")


def test_ollama_needs_no_key():
    model = OpenAICompatModel("qwen3:8b", provider="ollama")
    assert model.base_url == "http://localhost:11434/v1"


def test_make_model_dispatch():
    assert isinstance(make_model(ModelConfig(provider="heuristic", name="tests+lint")), HeuristicReviewer)
    assert make_model(ModelConfig(provider="ollama", name="qwen3:8b")).provider == "ollama"
    with pytest.raises(ValueError):
        make_model(ModelConfig(provider="nope", name="x"))
