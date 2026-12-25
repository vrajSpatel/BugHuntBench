"""Match findings to ground truth and compute the metrics.

A finding is correct when it names the planted file and its line range
overlaps the planted range (with a small tolerance, because models are often
one line off). Two extra rules keep the score honest:

* Each planted bug can be matched once. Further findings on the same bug are
  "duplicates": they don't help and don't count as false alarms.
* A finding wider than `max_span` lines is "too broad" and counts as wrong.
  Otherwise "lines 1-400 of service.py" would catch every bug in the file.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass, field

from .cases import Case

LABELS = ("tp", "fp", "duplicate", "too_broad")


def normalize_path(path: str) -> str:
    path = path.strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path.lstrip("/")


def overlaps(start: int, end: int, truth: tuple[int, int], tolerance: int = 0) -> bool:
    lo, hi = truth
    return start <= hi + tolerance and end >= lo - tolerance


@dataclass
class CaseScore:
    case_id: str
    is_clean: bool
    caught: bool
    tp: int = 0
    fp: int = 0
    duplicates: int = 0
    too_broad: int = 0
    labels: list[str] = field(default_factory=list)  # one per finding, same order as given

    @property
    def n_findings(self) -> int:
        return len(self.labels)

    @property
    def false_alarm(self) -> bool:
        """For clean cases: did the agent report anything at all?"""
        return self.is_clean and self.n_findings > 0

    def to_dict(self) -> dict:
        data = asdict(self)
        data["n_findings"] = self.n_findings
        return data


def score_case(
    case: Case,
    findings: Iterable[dict],
    tolerance: int = 1,
    max_span: int = 15,
    min_confidence: float = 0.0,
) -> CaseScore:
    findings = list(findings)
    score = CaseScore(case.id, case.is_clean, caught=False, labels=[""] * len(findings))
    # strongest claims first, so a confident correct finding wins the match
    order = sorted(range(len(findings)), key=lambda i: -float(findings[i].get("confidence", 0)))
    for i in order:
        f = findings[i]
        if float(f.get("confidence", 0)) < min_confidence:
            score.labels[i] = "ignored"
            continue
        start, end = sorted((int(f["start_line"]), int(f["end_line"])))
        same_file = not case.is_clean and normalize_path(f["file"]) == case.file
        if same_file and case.lines and overlaps(start, end, case.lines, tolerance):
            if end - start + 1 > max_span:
                label = "too_broad"
            elif not score.caught:
                label = "tp"
                score.caught = True
            else:
                label = "duplicate"
        else:
            label = "fp"
        score.labels[i] = label
    score.tp = score.labels.count("tp")
    score.fp = score.labels.count("fp")
    score.duplicates = score.labels.count("duplicate")
    score.too_broad = score.labels.count("too_broad")
    return score


def _ratio(num: float, den: float) -> float | None:
    return num / den if den else None


def summarize(scores: list[CaseScore]) -> dict:
    bugs = [s for s in scores if not s.is_clean]
    clean = [s for s in scores if s.is_clean]
    tp = sum(s.tp for s in scores)
    wrong = sum(s.fp + s.too_broad for s in scores)
    caught = sum(s.caught for s in bugs)
    return {
        "cases": len(scores),
        "bug_cases": len(bugs),
        "clean_cases": len(clean),
        "caught": caught,
        "recall": _ratio(caught, len(bugs)),
        "precision": _ratio(tp, tp + wrong),
        "false_findings": wrong,
        "duplicates": sum(s.duplicates for s in scores),
        "clean_flagged": sum(s.false_alarm for s in clean),
        "false_alarm_rate": _ratio(sum(s.false_alarm for s in clean), len(clean)),
        "findings": sum(s.n_findings for s in scores),
    }
