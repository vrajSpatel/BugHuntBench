import pytest

from bughunt.tools import ALL_TOOLS, SPECS, ToolBox, ToolError, ToolLimits, validate_args


@pytest.fixture
def box(tiny_repo, fake_sandbox):
    return ToolBox(tiny_repo, "python", fake_sandbox)


def test_list_files_skips_hidden_and_cache_dirs(box):
    out = box.execute("list_files", {}).content
    assert out.splitlines() == ["README.md (1 lines)", "pkg/core.py (6 lines)", "pkg/util.js (1 lines)"]


def test_list_files_pattern_and_subdir(box):
    assert box.execute("list_files", {"path": "pkg", "pattern": "*.js"}).content == "pkg/util.js (1 lines)"


def test_read_file_numbers_lines_and_respects_ranges(box):
    out = box.execute("read_file", {"path": "pkg/core.py", "start_line": 5, "end_line": 6}).content
    assert out.splitlines() == ["pkg/core.py (lines 5-6 of 6)", "   5| def div(a, b):", "   6|     return a // b"]


def test_read_file_caps_lines_and_says_there_is_more(tiny_repo, fake_sandbox):
    box = ToolBox(tiny_repo, "python", fake_sandbox, limits=ToolLimits(max_read_lines=2))
    out = box.execute("read_file", {"path": "pkg/core.py"}).content
    assert "(lines 1-2 of 6)" in out
    assert "start_line=3" in out


def test_read_file_past_the_end_is_an_error(box):
    result = box.execute("read_file", {"path": "pkg/core.py", "start_line": 99})
    assert result.is_error and "past the end" in result.content


@pytest.mark.parametrize("path", ["../outside.txt", "/etc/passwd", "C:/Windows/win.ini", "pkg/../../x"])
def test_paths_cannot_escape_the_repo(box, path):
    result = box.execute("read_file", {"path": path})
    assert result.is_error


def test_search_plain_regex_and_glob(box):
    assert box.execute("search", {"pattern": "a // b"}).content == "pkg/core.py:6: return a // b"
    assert "pkg/core.py:1:" in box.execute("search", {"pattern": r"def \w+\(a", "regex": True}).content
    assert box.execute("search", {"pattern": "x", "glob": "*.md"}).content == "No matches."
    assert "README.md:1" in box.execute("search", {"pattern": "TINY", "ignore_case": True}).content


def test_search_bad_regex_is_reported(box):
    result = box.execute("search", {"pattern": "(", "regex": True})
    assert result.is_error and "invalid regex" in result.content


def test_run_tests_is_cached_per_review(box, fake_sandbox):
    first = box.execute("run_tests", {}).content
    second = box.execute("run_tests", {}).content
    assert fake_sandbox.calls == 1
    assert first.startswith("1 failed, 4 passed")
    assert second.startswith("[Identical to call #1")


def test_run_tests_needs_a_sandbox(tiny_repo):
    with pytest.raises(ValueError):
        ToolBox(tiny_repo, "python", None)
    ToolBox(tiny_repo, "python", None, enabled=[t for t in ALL_TOOLS if t != "run_tests"])


def test_report_bug_records_a_finding(box):
    result = box.execute(
        "report_bug",
        {"file": "./pkg/core.py", "start_line": 6, "end_line": 6, "explanation": "floor division", "confidence": 0.8},
    )
    assert not result.is_error
    assert box.findings[0].file == "pkg/core.py"
    assert (box.findings[0].start_line, box.findings[0].end_line) == (6, 6)


def test_report_bug_swaps_reversed_ranges_and_coerces_strings(box):
    box.execute("report_bug", {"file": "pkg/core.py", "start_line": "6", "end_line": "5", "explanation": "x", "confidence": "0.5"})
    assert (box.findings[0].start_line, box.findings[0].end_line) == (5, 6)


@pytest.mark.parametrize(
    "args, message",
    [
        ({"file": "pkg/core.py", "start_line": 1, "end_line": 1, "explanation": "x"}, "missing"),
        ({"file": "pkg/core.py", "start_line": 1, "end_line": 1, "explanation": "x", "confidence": 2}, "<= 1"),
        ({"file": "nope.py", "start_line": 1, "end_line": 1, "explanation": "x", "confidence": 0.5}, "does not exist"),
        ({"file": "pkg/core.py", "start_line": 50, "end_line": 51, "explanation": "x", "confidence": 0.5}, "only has"),
        ({"file": "pkg/core.py", "start_line": 0, "end_line": 1, "explanation": "x", "confidence": 0.5}, ">= 1"),
    ],
)
def test_report_bug_validation(box, args, message):
    result = box.execute("report_bug", args)
    assert result.is_error and message in result.content
    assert box.findings == []


def test_report_bug_limit(tiny_repo, fake_sandbox):
    box = ToolBox(tiny_repo, "python", fake_sandbox, limits=ToolLimits(max_findings=1))
    args = {"file": "pkg/core.py", "start_line": 1, "end_line": 1, "explanation": "x", "confidence": 0.5}
    assert not box.execute("report_bug", args).is_error
    assert box.execute("report_bug", args).is_error


def test_unknown_and_disabled_tools(tiny_repo):
    box = ToolBox(tiny_repo, "python", None, enabled=["read_file", "report_bug"])
    assert box.execute("shell", {"cmd": "rm -rf /"}).is_error
    assert box.execute("list_files", {}).is_error
    assert [s.name for s in box.specs] == ["read_file", "report_bug"]


def test_results_are_size_capped(tiny_repo, fake_sandbox):
    box = ToolBox(tiny_repo, "python", fake_sandbox, limits=ToolLimits(max_result_chars=40))
    out = box.execute("read_file", {"path": "pkg/core.py"}).content
    assert "[output truncated" in out


def test_validate_args_drops_unknown_keys_and_checks_types():
    assert validate_args(SPECS["read_file"], {"path": "a", "junk": 1}) == {"path": "a"}
    with pytest.raises(ToolError):
        validate_args(SPECS["read_file"], {"path": 3})
    with pytest.raises(ToolError):
        validate_args(SPECS["search"], {"pattern": "x", "regex": "maybe"})
