"""Benchmark cases: loading the catalog and checking it is consistent."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from .paths import CASES_DIR, TARGETS_DIR

BUG_TYPES = (
    "off-by-one",
    "wrong-comparison",
    "missing-await",
    "swapped-arguments",
    "null-check-removed",
    "wrong-default",
    "timezone",
    "integer-division",
    "mutable-default",
    "sql-injection",
    "race-condition",
    "wrong-http-status",
)
LANGUAGES = ("python", "javascript")


@dataclass(frozen=True)
class Patch:
    file: str
    find: str
    replace: str


@dataclass(frozen=True)
class Case:
    id: str
    repo: str
    language: str
    bug_type: str  # "none" for clean cases
    description: str
    patch: Patch | None = None
    lines: tuple[int, int] | None = None  # inclusive, in the patched file
    caught_by_tests: bool | None = None

    @property
    def is_clean(self) -> bool:
        return self.bug_type == "none"

    @property
    def file(self) -> str | None:
        """File holding the planted bug (None for clean cases)."""
        if self.is_clean or self.patch is None:
            return None
        return self.patch.file


def _parse_case(raw: dict, repo: str, language: str, source: Path) -> Case:
    patch = None
    if "find" in raw:
        patch = Patch(file=raw["file"], find=raw["find"], replace=raw["replace"])
    lines = tuple(raw["lines"]) if "lines" in raw else None
    try:
        return Case(
            id=raw["id"],
            repo=repo,
            language=language,
            bug_type=raw["bug_type"],
            description=raw["description"],
            patch=patch,
            lines=lines,  # type: ignore[arg-type]
            caught_by_tests=raw.get("caught_by_tests"),
        )
    except KeyError as exc:
        raise ValueError(f"{source.name}: case {raw.get('id', '?')} is missing {exc}") from None


def load_cases(cases_dir: Path = CASES_DIR) -> list[Case]:
    cases: list[Case] = []
    for path in sorted(cases_dir.glob("*.toml")):
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        repo, language = data["repo"], data["language"]
        cases.extend(_parse_case(raw, repo, language, path) for raw in data.get("case", []))
    return cases


def select_cases(cases: list[Case], spec: str | list[str] | None) -> list[Case]:
    """Filter by a spec: "all", a repo name, "bugs", "clean", or a list of ids."""
    if spec in (None, "all"):
        return list(cases)
    if isinstance(spec, str):
        if spec == "bugs":
            return [c for c in cases if not c.is_clean]
        if spec == "clean":
            return [c for c in cases if c.is_clean]
        repos = {c.repo for c in cases}
        if spec in repos:
            return [c for c in cases if c.repo == spec]
        spec = [s.strip() for s in spec.split(",") if s.strip()]
    by_id = {c.id: c for c in cases}
    missing = [s for s in spec if s not in by_id]
    if missing:
        raise KeyError(f"unknown case ids: {', '.join(missing)}")
    return [by_id[s] for s in spec]


def patch_span(source: str, patch: Patch) -> tuple[str, tuple[int, int]]:
    """Apply `patch` to `source`; return the new text and the replaced line span."""
    count = source.count(patch.find)
    if count != 1:
        raise ValueError(f"patch target must occur exactly once in {patch.file}, found {count}")
    start = source.index(patch.find)
    patched = source[:start] + patch.replace + source[start + len(patch.find):]
    first = patched.count("\n", 0, start) + 1
    last = first + patch.replace.count("\n")
    return patched, (first, last)


def validate_cases(cases: list[Case], targets_dir: Path = TARGETS_DIR) -> list[str]:
    """Return a list of human-readable problems. Empty means the catalog is fine."""
    problems: list[str] = []
    seen: set[str] = set()
    for case in cases:
        where = f"{case.id}:"
        if case.id in seen:
            problems.append(f"{where} duplicate id")
        seen.add(case.id)
        if case.language not in LANGUAGES:
            problems.append(f"{where} unknown language {case.language!r}")
        if not (targets_dir / case.repo).is_dir():
            problems.append(f"{where} target repo {case.repo!r} not found")
            continue
        if case.is_clean:
            if case.lines is not None:
                problems.append(f"{where} clean cases must not have a line range")
        else:
            if case.bug_type not in BUG_TYPES:
                problems.append(f"{where} unknown bug type {case.bug_type!r}")
            if case.patch is None or case.lines is None:
                problems.append(f"{where} bug cases need a patch and a line range")
                continue
            if case.caught_by_tests is None:
                problems.append(f"{where} caught_by_tests is not recorded")
        if case.patch is None:
            continue
        target = targets_dir / case.repo / case.patch.file
        if not target.is_file():
            problems.append(f"{where} {case.patch.file} does not exist")
            continue
        try:
            _, (first, last) = patch_span(target.read_text(encoding="utf-8"), case.patch)
        except ValueError as exc:
            problems.append(f"{where} {exc}")
            continue
        if case.lines is not None:
            start, end = case.lines
            if not (first <= start <= end <= last):
                problems.append(
                    f"{where} ground truth {start}-{end} is outside the patched span {first}-{last}"
                )
    return problems
