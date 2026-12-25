import pytest

from bughunt.config import config_from_dict, load_config, load_prompt, load_suite, with_overrides
from bughunt.paths import CONFIGS_DIR


@pytest.mark.parametrize("path", sorted(CONFIGS_DIR.glob("*.toml")), ids=lambda p: p.name)
def test_every_config_in_the_repo_loads(path):
    if path.name == "pricing.toml":
        pytest.skip("not a run config")
    cfg = load_config(path)
    load_prompt(cfg.agent.prompt)


@pytest.mark.parametrize("path", sorted((CONFIGS_DIR / "suites").glob("*.toml")), ids=lambda p: p.name)
def test_every_suite_loads_with_unique_variant_names(path):
    suite = load_suite(path)
    names = [v.name for v in suite.variants]
    assert len(names) == len(set(names)) and all(n.startswith(suite.name + "/") for n in names)


def test_llm_suite_covers_the_required_ablations():
    variants = {v.name.split("/")[1]: v for v in load_suite(CONFIGS_DIR / "suites" / "llm-free.toml").variants}
    main = variants["main"]
    assert main.eval.repeats == 3
    assert "run_tests" not in variants["no-tests"].agent.tools
    assert {variants["prompt-v1"].agent.prompt, main.agent.prompt, variants["prompt-v3"].agent.prompt} == {"v1", "v2", "v3"}
    assert (variants["steps-10"].agent.max_steps, main.agent.max_steps) == (10, 25)
    assert variants["larger-model"].model.name != main.model.name


def test_unknown_keys_are_rejected():
    with pytest.raises(ValueError, match="unknown keys"):
        config_from_dict({"name": "x", "agent": {"max_step": 10}})
    with pytest.raises(ValueError, match="top-level"):
        config_from_dict({"name": "x", "modle": {}})


def test_report_bug_is_mandatory():
    with pytest.raises(ValueError, match="report_bug"):
        config_from_dict({"name": "x", "agent": {"tools": ["read_file"]}})


def test_overrides():
    base = config_from_dict({"name": "base"})
    changed = with_overrides(base, {"agent.max_steps": 10, "model.name": "tests-only"}, name="v")
    assert (changed.name, changed.agent.max_steps, changed.model.name) == ("v", 10, "tests-only")
    assert base.agent.max_steps == 25
    with pytest.raises(ValueError):
        with_overrides(base, {"max_steps": 3})
