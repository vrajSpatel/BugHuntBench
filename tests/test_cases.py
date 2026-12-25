from collections import Counter

import pytest

from bughunt.cases import BUG_TYPES, Case, Patch, patch_span, select_cases, validate_cases


def test_catalog_has_30_bugs_and_5_clean_cases(all_cases):
    assert len([c for c in all_cases if not c.is_clean]) == 30
    assert len([c for c in all_cases if c.is_clean]) == 5


def test_catalog_is_consistent(all_cases):
    assert validate_cases(all_cases) == []


def test_every_bug_type_appears_at_least_twice(all_cases):
    counts = Counter(c.bug_type for c in all_cases if not c.is_clean)
    assert set(counts) == set(BUG_TYPES)
    assert min(counts.values()) >= 2


def test_mix_of_bugs_the_tests_catch_and_miss(all_cases):
    bugs = [c for c in all_cases if not c.is_clean]
    caught = sum(c.caught_by_tests for c in bugs)
    assert 10 <= caught <= 20


def test_both_repos_have_clean_cases(all_cases):
    assert {c.repo for c in all_cases if c.is_clean} == {"inventory", "pricing"}


def test_patch_span_single_line():
    src = "a = 1\nb = 2\nc = 3\n"
    patched, span = patch_span(src, Patch("x.py", "b = 2", "b = 20"))
    assert patched == "a = 1\nb = 20\nc = 3\n"
    assert span == (2, 2)


def test_patch_span_multi_line_and_removal():
    src = "def f(x):\n    if x is None:\n        return 0\n    return x\n"
    patch = Patch("x.py", "def f(x):\n    if x is None:\n        return 0\n    return x", "def f(x):\n    return x")
    patched, span = patch_span(src, patch)
    assert patched == "def f(x):\n    return x\n"
    assert span == (1, 2)


@pytest.mark.parametrize("source", ["nothing here\n", "dup\ndup\n"])
def test_patch_must_match_exactly_once(source):
    with pytest.raises(ValueError, match="exactly once"):
        patch_span(source, Patch("x.py", "dup", "x"))


def test_validate_flags_ground_truth_outside_the_patch(all_cases):
    good = next(c for c in all_cases if c.id == "inv-01")
    bad = Case(**{**good.__dict__, "id": "inv-01-bad", "lines": (1, 3)})
    problems = validate_cases([bad])
    assert any("outside the patched span" in p for p in problems)


def test_validate_flags_unknown_bug_type(all_cases):
    good = next(c for c in all_cases if c.id == "js-01")
    bad = Case(**{**good.__dict__, "bug_type": "typo"})
    assert any("unknown bug type" in p for p in validate_cases([bad]))


def test_select_cases(all_cases):
    assert len(select_cases(all_cases, "all")) == 35
    assert len(select_cases(all_cases, "clean")) == 5
    assert len(select_cases(all_cases, "bugs")) == 30
    assert {c.repo for c in select_cases(all_cases, "pricing")} == {"pricing"}
    assert [c.id for c in select_cases(all_cases, "js-02, inv-01")] == ["js-02", "inv-01"]
    with pytest.raises(KeyError):
        select_cases(all_cases, ["nope"])
