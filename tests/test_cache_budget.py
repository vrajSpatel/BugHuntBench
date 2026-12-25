import json

import pytest

from bughunt import budget
from bughunt.config import ModelConfig, RunConfig, with_overrides
from bughunt.llm.base import Usage
from bughunt.llm.cache import CachedModel, ResponseCache
from bughunt.llm.pricing import FREE, Price, price_for
from bughunt.llm.scripted import ScriptedModel, final_turn, tool_turn
from bughunt.tools import SPECS


def test_cached_model_serves_repeats_from_disk(tmp_path):
    inner = ScriptedModel([tool_turn(("list_files", {})), final_turn("second answer")])
    model = CachedModel(inner, ResponseCache(tmp_path))
    msgs = [{"role": "user", "content": "hi"}]
    first = model.complete("sys", msgs, [SPECS["list_files"]])
    again = model.complete("sys", msgs, [SPECS["list_files"]])
    assert again.cached and not first.cached
    assert again.tool_calls[0].name == "list_files"
    assert (model.hits, model.misses) == (1, 1)
    assert len(inner.requests) == 1


def test_sample_index_gives_repeats_their_own_answers(tmp_path):
    cache = ResponseCache(tmp_path)
    msgs = [{"role": "user", "content": "hi"}]
    CachedModel(ScriptedModel([final_turn("a")]), cache, sample=0).complete("sys", msgs, [])
    second = CachedModel(ScriptedModel([final_turn("b")]), cache, sample=1).complete("sys", msgs, [])
    assert second.text == "b" and not second.cached


def test_cache_key_ignores_dict_order():
    assert ResponseCache.key({"a": 1, "b": [1, 2]}) == ResponseCache.key({"b": [1, 2], "a": 1})


def test_corrupt_cache_file_is_a_miss(tmp_path):
    cache = ResponseCache(tmp_path)
    cache.put("abcd", {"x": 1})
    (tmp_path / "ab" / "abcd.json").write_text("{not json", encoding="utf-8")
    assert cache.get("abcd") is None


def test_price_math():
    price = Price(input=2.0, output=10.0, cache_read=0.1, cache_write=2.5)
    usage = Usage(input_tokens=1_000_000, output_tokens=100_000, cache_read_tokens=2_000_000, cache_write_tokens=0)
    assert price.cost(usage) == pytest.approx(2.0 + 1.0 + 0.2)


def test_price_lookup():
    assert price_for("ollama", "anything") == FREE
    assert price_for("anthropic", "claude-haiku-5-5").input == pytest.approx(0.10)
    assert price_for("openai", "some-unknown-model") is None


def test_heuristic_runs_are_free():
    est = budget.estimate(RunConfig(name="b"), n_cases=35)
    assert est.dollars == 0 and est.input_tokens == 0 and est.case_runs == 35


def test_guess_grows_with_step_limit():
    base = RunConfig(name="x", model=ModelConfig(provider="anthropic", name="claude-haiku-5-5"))
    small = budget.per_case_guess(with_overrides(base, {"agent.max_steps": 5}))
    large = budget.per_case_guess(with_overrides(base, {"agent.max_steps": 25}))
    assert large[0] > small[0] * 2


def test_unknown_price_gives_no_dollar_figure(tmp_path):
    cfg = RunConfig(name="x", model=ModelConfig(provider="openai", name="mystery"))
    est = budget.estimate(cfg, 35, results_dir=tmp_path)
    assert est.dollars is None and "unknown" in est.describe()


def test_measured_tokens_replace_the_guess(tmp_path):
    cfg = RunConfig(name="old", model=ModelConfig(provider="anthropic", name="claude-haiku-5-5"))
    run = tmp_path / "old"
    (run / "repeat-0" / "cases").mkdir(parents=True)
    (run / "config.json").write_text(json.dumps(cfg.to_dict()), encoding="utf-8")
    for i in range(2):
        usage = Usage(input_tokens=10_000, output_tokens=1_000).to_dict()
        (run / "repeat-0" / "cases" / f"c{i}.json").write_text(json.dumps({"usage": usage}), encoding="utf-8")
    est = budget.estimate(cfg, 10, results_dir=tmp_path)
    assert est.input_tokens == 100_000 and est.output_tokens == 10_000
    assert "measured" in est.basis
