import pytest

from bughunt.agent import ReviewAgent, build_task
from bughunt.config import AgentSettings
from bughunt.injector import cleanup, materialize
from bughunt.llm.heuristic import (
    HeuristicReviewer,
    _floating_promises,
    _mutable_defaults,
    find_definitions,
    is_test_file,
    lint,
    words,
)
from bughunt.sandbox import LocalSandbox
from bughunt.scoring import score_case
from bughunt.tools import ALL_TOOLS, ToolBox

from .conftest import HAS_NODE


def test_words_splits_camel_and_snake_case():
    assert words("addBusinessDays skips weekends") == ["add", "business", "days", "skips", "weekends"]
    assert words("test_reserve_persists") == ["test", "reserve", "persists"]


@pytest.mark.parametrize("path, expected", [
    ("tests/test_api.py", True), ("test/dates.test.js", True), ("src/dates.js", False), ("inventory/api.py", False),
])
def test_is_test_file(path, expected):
    assert is_test_file(path) is expected


def test_mutable_default_rule_only_looks_at_signatures():
    lines = [
        "def f(items, seen={}):",
        "    call(x, opts=[])",          # a call site, not a default
        "def g(",
        "    self, a: int, cache: dict[str, int] = {}",
        ") -> None:",
        "def h(x=None):",
    ]
    assert _mutable_defaults(lines) == [1, 4]


def test_floating_promise_rule():
    lines = [
        "class A {",
        "  async load(id) { return 1; }",
        "  async run() {",
        "    const x = this.load(1);",   # not awaited
        "    const y = await this.load(2);",
        "    return this.load(3);",
        "  }",
        "}",
    ]
    assert _floating_promises(lines) == [4]


def test_lint_skips_test_files_and_sorts_by_severity():
    files = {
        "app/db.py": ['    rows = conn.execute(f"SELECT * FROM t WHERE id = {x}")', "def f(a=[]):"],
        "tests/test_db.py": ['conn.execute(f"SELECT {1}")'],
    }
    hits = lint(files)
    assert [(h.file, h.start) for h in hits] == [("app/db.py", 1), ("app/db.py", 2)]
    assert hits[0].explanation.startswith("[sql-string-formatting]")


def test_find_definitions_python_and_js():
    files = {
        "pkg/a.py": ["class S:", "    def get(self, x):", "        return x", "", "def top():", "    pass"],
        "src/b.js": ["export function addDays(d, n) {", "  return d;", "}", "class R {", "  async getRate(a) {", "    return 1;", "  }", "}"],
        "tests/test_a.py": ["def test_get():", "    pass"],
    }
    defs = find_definitions(files)
    assert defs["get"] == [("pkg/a.py", 2, 3)]
    assert defs["addDays"] == [("src/b.js", 1, 3)]
    assert defs["getRate"] == [("src/b.js", 5, 7)]
    assert "test_get" not in defs


def test_heuristic_rejects_unknown_modes():
    with pytest.raises(ValueError):
        HeuristicReviewer("tests+magic")


def review(case, model_name="tests+lint", tools=ALL_TOOLS):
    workdir = materialize(case)
    try:
        box = ToolBox(workdir, case.language, LocalSandbox(), enabled=tools)
        agent = ReviewAgent(HeuristicReviewer(model_name), box, "", AgentSettings(tools=list(tools)))
        result = agent.run(build_task(case.repo, case.language, tools))
    finally:
        cleanup(workdir)
    return result, score_case(case, [f.to_dict() for f in result.findings])


def test_follows_a_traceback_into_the_source(case_by_id):
    result, score = review(case_by_id("inv-06"))
    assert score.caught
    assert result.findings[0].confidence == 0.8  # came from a source frame, not name matching


def test_blames_the_function_named_by_the_failing_test(case_by_id):
    _, score = review(case_by_id("inv-04"))
    assert score.caught


def test_lint_fallback_when_tests_pass(case_by_id):
    _, score = review(case_by_id("inv-13"))
    assert score.caught


def test_tests_only_mode_stays_quiet_when_tests_pass(case_by_id):
    result, _ = review(case_by_id("inv-13"), model_name="tests-only")
    assert result.findings == [] and result.stop_reason == "finished"


@pytest.mark.skipif(not HAS_NODE, reason="node is not installed")
def test_javascript_case_without_run_tests(case_by_id):
    tools = [t for t in ALL_TOOLS if t != "run_tests"]
    result, score = review(case_by_id("js-05"), tools=tools)
    assert score.caught  # floating-promise rule
    assert all(f.explanation.startswith("[") for f in result.findings)
