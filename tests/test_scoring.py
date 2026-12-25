import pytest

from bughunt.cases import Case, Patch
from bughunt.scoring import normalize_path, overlaps, score_case, summarize

BUG = Case(
    id="b1", repo="r", language="python", bug_type="off-by-one", description="",
    patch=Patch("pkg/core.py", "x", "y"), lines=(10, 12), caught_by_tests=True,
)
CLEAN = Case(id="c1", repo="r", language="python", bug_type="none", description="")


def finding(file="pkg/core.py", start=10, end=10, confidence=0.9):
    return {"file": file, "start_line": start, "end_line": end, "explanation": "", "confidence": confidence}


def test_overlap_with_tolerance():
    assert overlaps(12, 14, (10, 12))
    assert not overlaps(14, 15, (10, 12))
    assert overlaps(13, 13, (10, 12), tolerance=1)
    assert overlaps(8, 9, (10, 12), tolerance=1)


@pytest.mark.parametrize("raw, expected", [("./pkg/core.py", "pkg/core.py"), ("pkg\\core.py", "pkg/core.py"), ("/pkg/a.py", "pkg/a.py")])
def test_normalize_path(raw, expected):
    assert normalize_path(raw) == expected


def test_correct_finding_is_a_true_positive():
    score = score_case(BUG, [finding()])
    assert score.caught and score.labels == ["tp"]


def test_tolerance_counts_off_by_one_line_reports():
    assert score_case(BUG, [finding(start=13, end=13)], tolerance=1).caught
    assert not score_case(BUG, [finding(start=13, end=13)], tolerance=0).caught


def test_wrong_file_or_lines_are_false_positives():
    score = score_case(BUG, [finding(file="pkg/other.py"), finding(start=40, end=41)])
    assert not score.caught
    assert score.labels == ["fp", "fp"]


def test_second_match_is_a_duplicate_not_a_false_alarm():
    score = score_case(BUG, [finding(confidence=0.5), finding(start=11, end=11, confidence=0.9)])
    assert score.labels == ["duplicate", "tp"]  # the more confident one wins the match
    assert score.fp == 0


def test_too_broad_findings_do_not_count():
    score = score_case(BUG, [finding(start=1, end=200)], max_span=15)
    assert not score.caught and score.labels == ["too_broad"]


def test_any_finding_on_a_clean_case_is_a_false_alarm():
    assert score_case(CLEAN, []).false_alarm is False
    score = score_case(CLEAN, [finding()])
    assert score.false_alarm and score.labels == ["fp"]


def test_min_confidence_ignores_weak_findings():
    score = score_case(BUG, [finding(confidence=0.2)], min_confidence=0.5)
    assert not score.caught and score.labels == ["ignored"]


def test_summarize():
    scores = [
        score_case(BUG, [finding()]),                         # caught
        score_case(BUG, [finding(file="x.py")]),              # missed, 1 fp
        score_case(CLEAN, []),                                # quiet
        score_case(CLEAN, [finding(), finding(start=2)]),     # false alarm, 2 fp
    ]
    s = summarize(scores)
    assert s["caught"] == 1 and s["bug_cases"] == 2
    assert s["recall"] == 0.5
    assert s["precision"] == pytest.approx(1 / 4)
    assert s["clean_flagged"] == 1 and s["false_alarm_rate"] == 0.5
    assert s["false_findings"] == 3


def test_summarize_handles_no_findings():
    s = summarize([score_case(BUG, [])])
    assert s["precision"] is None and s["recall"] == 0.0
