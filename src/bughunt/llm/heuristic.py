"""A no-LLM baseline that drives the same agent loop and tools.

It reviews like a careful but unimaginative engineer:

  1. run the tests, if it's allowed to;
  2. list and read every source file;
  3. if tests failed, blame the code the failures point at: a source frame in
     the traceback when there is one, otherwise the function whose name best
     matches the failing test;
  4. if the tests passed (or it can't run them), report what a handful of
     classic lint rules flag.

It decides its next move from the conversation history alone, so it is
deterministic and needs no state. Its job is to answer "how far do tests plus
a linter get?", which is the bar an LLM reviewer has to clear.

A caveat I keep in mind: I wrote both the planted bugs and these rules. The
rules are standard ones (bandit B608, bugbear B006, flake8-datetimez,
no-floating-promises) and none of them knows about specific cases, but the
baseline's lint-only score is still best read as an upper bound for this
kind of tool.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePosixPath

from ..tools import ToolSpec
from .base import ModelTurn, ToolCall, Usage

SOURCE_SUFFIXES = (".py", ".js", ".mjs", ".cjs", ".ts")
STOP_WORDS = {"test", "tests", "the", "a", "an", "is", "are", "and", "or", "of", "to", "with", "it", "in", "on",
              "for", "by", "be", "should", "when", "new"}
MAX_FUNCTION_SPAN = 12


@dataclass
class Hit:
    file: str
    start: int
    end: int
    explanation: str
    confidence: float
    severity: int = 0


@dataclass
class LintRule:
    name: str
    suffixes: tuple[str, ...]
    severity: int
    confidence: float
    message: str
    check: Callable[[list[str]], list[int]]  # returns 1-based line numbers


# --- small parsing helpers ----------------------------------------------------


def is_test_file(path: str) -> bool:
    parts = PurePosixPath(path).parts
    name = parts[-1]
    return any(p in ("test", "tests", "__tests__") for p in parts[:-1]) or name.startswith("test_") or ".test." in name


def words(text: str) -> list[str]:
    """Split identifiers and sentences into lowercase words (camelCase aware)."""
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return [w for w in re.split(r"[^A-Za-z0-9]+", text.lower()) if w]


def _history(messages: list[dict]) -> list[tuple[str, dict, str]]:
    """(tool name, arguments, result) for every tool call so far, in order."""
    results = {m["tool_call_id"]: m["content"] for m in messages if m["role"] == "tool"}
    calls = []
    for message in messages:
        if message["role"] == "assistant":
            for call in message.get("tool_calls", []):
                calls.append((call["name"], call["arguments"], results.get(call["id"], "")))
    return calls


_LISTING = re.compile(r"^(?P<path>\S+) \((?P<lines>\d+) lines\)$")
_READ_HEADER = re.compile(r"^(?P<path>\S+) \(lines (?P<start>\d+)-(?P<end>\d+) of (?P<total>\d+)\)$")
_NUMBERED = re.compile(r"^\s*(?P<no>\d+)\| ?(?P<text>.*)$")


def _parse_listing(text: str) -> list[tuple[str, int]]:
    out = []
    for line in text.splitlines():
        match = _LISTING.match(line.strip())
        if match:
            out.append((match["path"], int(match["lines"])))
    return out


def _parse_reads(calls: list[tuple[str, dict, str]]) -> dict[str, list[str]]:
    """Rebuild file contents from read_file results."""
    files: dict[str, dict[int, str]] = {}
    totals: dict[str, int] = {}
    for name, _, result in calls:
        if name != "read_file" or result.startswith("Error"):
            continue
        lines = result.splitlines()
        if lines and lines[0].startswith("[Identical"):
            lines = lines[1:]
        if not lines:
            continue
        header = _READ_HEADER.match(lines[0])
        if not header:
            continue
        path = header["path"]
        totals[path] = int(header["total"])
        for line in lines[1:]:
            match = _NUMBERED.match(line)
            if match:
                files.setdefault(path, {})[int(match["no"])] = match["text"]
    return {path: [content.get(i, "") for i in range(1, totals[path] + 1)] for path, content in files.items()}


# --- function lookup ----------------------------------------------------------

_PY_DEF = re.compile(r"^(?P<indent>\s*)(?:async\s+)?def\s+(?P<name>\w+)\s*\(")
_JS_DEF = re.compile(
    r"^(?P<indent>\s*)(?:export\s+)?(?:async\s+)?(?:function\s+(?P<fn>\w+)\s*\(|(?P<method>\w+)\s*\([^)]*\)\s*\{)"
)
_JS_KEYWORDS = {"if", "for", "while", "switch", "catch", "function", "return", "constructor"}


def find_definitions(files: dict[str, list[str]]) -> dict[str, list[tuple[str, int, int]]]:
    """name -> [(file, first line, last line)] for functions in non-test files."""
    defs: dict[str, list[tuple[str, int, int]]] = {}
    for path, lines in files.items():
        if is_test_file(path) or not path.endswith(SOURCE_SUFFIXES):
            continue
        is_py = path.endswith(".py")
        for i, line in enumerate(lines):
            if is_py:
                match = _PY_DEF.match(line)
                name = match["name"] if match else None
            else:
                match = _JS_DEF.match(line)
                name = (match["fn"] or match["method"]) if match else None
                if name in _JS_KEYWORDS:
                    name = None
            if not name:
                continue
            end = _py_block_end(lines, i) if is_py else _js_block_end(lines, i)
            defs.setdefault(name, []).append((path, i + 1, end))
    return defs


def _py_block_end(lines: list[str], start: int) -> int:
    indent = len(lines[start]) - len(lines[start].lstrip())
    last = start
    for j in range(start + 1, len(lines)):
        text = lines[j]
        if not text.strip():
            continue
        if len(text) - len(text.lstrip()) <= indent and not text.lstrip().startswith((")", "]", "}")):
            break
        last = j
    return last + 1


def _js_block_end(lines: list[str], start: int) -> int:
    depth = 0
    seen_open = False
    for j in range(start, len(lines)):
        depth += lines[j].count("{") - lines[j].count("}")
        seen_open = seen_open or "{" in lines[j]
        if seen_open and depth <= 0:
            return j + 1
    return start + 1


# --- lint rules ---------------------------------------------------------------


def _regex_rule(pattern: str) -> Callable[[list[str]], list[int]]:
    compiled = re.compile(pattern)
    return lambda lines: [i + 1 for i, line in enumerate(lines) if compiled.search(line)]


def _mutable_defaults(lines: list[str]) -> list[int]:
    """B006: a mutable literal as a parameter default (only inside def signatures)."""
    default = re.compile(r"[(,]\s*\w+\s*(?::[^=()]*)?=\s*(?:\[\]|\{\}|set\(\)|dict\(\)|list\(\))\s*(?:[,)]|$)")
    hits = []
    in_signature = False
    for i, line in enumerate(lines):
        if _PY_DEF.match(line):
            in_signature = True
        if in_signature:
            if default.search(line):
                hits.append(i + 1)
            if re.search(r"\)\s*(->.*)?:\s*(#.*)?$", line):
                in_signature = False
    return hits


def _floating_promises(lines: list[str]) -> list[int]:
    """Calls to an async method of this file whose promise is neither awaited nor returned."""
    async_names = {m.group(1) for line in lines for m in re.finditer(r"\basync\s+(?:function\s+)?(\w+)\s*\(", line)}
    handled = re.compile(r"\bawait\b|\breturn\b|\.then\(|\.catch\(|Promise\.(?:all|race|allSettled)")
    hits = []
    for i, line in enumerate(lines):
        if handled.search(line):
            continue
        if any(re.search(rf"\bthis\.(?:\w+\.)?{re.escape(name)}\(", line) for name in async_names):
            hits.append(i + 1)
    return hits


LINT_RULES = [
    LintRule(
        "sql-string-formatting", (".py",), 3, 0.45,
        "SQL statement built with string formatting (bandit B608); input can end up inside the query.",
        _regex_rule(r"(?i)\bf[\"'](?:SELECT|INSERT|UPDATE|DELETE)\b.*\{|[\"'](?:SELECT|INSERT|UPDATE|DELETE)\b[^\"']*[\"']\s*(?:%|\.format\()"),
    ),
    LintRule(
        "floating-promise", (".js", ".mjs", ".cjs", ".ts"), 2, 0.4,
        "Promise from an async call is never awaited (no-floating-promises); errors and ordering are lost.",
        _floating_promises,
    ),
    LintRule(
        "mutable-default-argument", (".py",), 2, 0.4,
        "Mutable default argument (bugbear B006); the same object is shared between calls.",
        _mutable_defaults,
    ),
    LintRule(
        "naive-datetime", (".py",), 1, 0.3,
        "Naive datetime (flake8-datetimez DTZ005/DTZ006); depends on the server's timezone.",
        _regex_rule(r"datetime\.(?:now|utcnow)\(\s*\)|datetime\.fromtimestamp\(\s*[^,()]+\)"),
    ),
]


def lint(files: dict[str, list[str]]) -> list[Hit]:
    hits = []
    for path, lines in files.items():
        if is_test_file(path):
            continue
        for rule in LINT_RULES:
            if path.endswith(rule.suffixes):
                for line_no in rule.check(lines):
                    hits.append(Hit(path, line_no, line_no, f"[{rule.name}] {rule.message}", rule.confidence, rule.severity))
    hits.sort(key=lambda h: (-h.severity, h.file, h.start))
    return hits


# --- test failure localisation ------------------------------------------------

_PY_FRAME = re.compile(r"^(?P<file>[\w./\\-]+\.py):(?P<line>\d+): in (?P<func>\S+)", re.MULTILINE)
_JS_FRAME = re.compile(r"(?P<file>[\w./\\-]+\.(?:m?js|cjs|ts)):(?P<line>\d+):\d+")
_PY_SECTION = re.compile(r"^_{3,} (?P<name>[\w\[\].:-]+(?: [\w\[\].:-]+)*) _{3,}$", re.MULTILINE)
_TAP_NOT_OK = re.compile(r"^\s*not ok \d+ - (?P<name>.+)$", re.MULTILINE)


def _failure_sections(language: str, output: str) -> list[tuple[str, str]]:
    """Split runner output into (test name, section text) per failing test."""
    pattern = _PY_SECTION if language == "python" else _TAP_NOT_OK
    marks = list(pattern.finditer(output))
    sections = []
    for i, mark in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(output)
        name = re.sub(r"\[.*\]$", "", mark["name"].strip())
        sections.append((name, output[mark.end():end]))
    return sections


def _source_frame(language: str, section: str, files: dict[str, list[str]]) -> tuple[str, int] | None:
    frames = []
    pattern = _PY_FRAME if language == "python" else _JS_FRAME
    for match in pattern.finditer(section):
        path = match["file"].replace("\\", "/").lstrip("./")
        if path in files and not is_test_file(path):
            frames.append((path, int(match["line"])))
    if not frames:
        return None
    # Python prints the innermost frame last; JS stacks print it first.
    return frames[-1] if language == "python" else frames[0]


def _test_body(name: str, files: dict[str, list[str]]) -> tuple[list[str], str]:
    """Source of the failing test (best effort) and the line that failed."""
    for path, lines in files.items():
        if not is_test_file(path):
            continue
        for i, line in enumerate(lines):
            if re.match(rf"\s*def {re.escape(name)}\(", line) or (f"'{name}'" in line or f'"{name}"' in line):
                end = _py_block_end(lines, i) if path.endswith(".py") else _js_block_end(lines, i)
                return lines[i:end], path
    return [], ""


def _blame_by_name(test_name: str, body: list[str], defs: dict[str, list[tuple[str, int, int]]]) -> tuple[str, int, int] | None:
    test_words = set(words(test_name)) - STOP_WORDS
    squashed = "".join(words(test_name))
    called = {}
    for line in body:
        for receiver, name in re.findall(r"(?:(\w+)\.)?(\w+)\(", line):
            called.setdefault(name, receiver)

    best, best_score = None, 0.0
    for name, locations in defs.items():
        name_words = set(words(name)) - STOP_WORDS
        score = 2.0 * len(name_words & test_words)
        # a multi-word name spelled out in the test name ("addBusinessDays skips...") is a strong hint
        if len(words(name)) > 1 and "".join(words(name)) in squashed:
            score += 2
        if name in called:
            score += 1
        if score <= 0:
            continue
        for path, start, end in locations:
            loc_score = score
            receiver = called.get(name) or ""
            if receiver and PurePosixPath(path).stem.lower() in receiver.lower():
                loc_score += 1
            if loc_score > best_score:
                best, best_score = (path, start, end), loc_score
    if best is None or best_score < 2:
        return None
    path, start, end = best
    return path, start, min(end, start + MAX_FUNCTION_SPAN - 1)


def localize_failures(language: str, output: str, files: dict[str, list[str]]) -> list[Hit]:
    defs = find_definitions(files)
    votes: Counter[tuple[str, int, int]] = Counter()
    why: dict[tuple[str, int, int], Hit] = {}
    for test_name, section in _failure_sections(language, output)[:8]:
        frame = _source_frame(language, section, files)
        if frame:
            path, line = frame
            key = (path, max(1, line - 1), line + 1)
            votes[key] += 2
            why.setdefault(key, Hit(path, key[1], key[2], f"Failing test `{test_name}` raises here.", 0.8))
            continue
        body, _ = _test_body(test_name, files)
        blamed = _blame_by_name(test_name, body, defs)
        if blamed:
            votes[blamed] += 1
            why.setdefault(blamed, Hit(blamed[0], blamed[1], blamed[2],
                                       f"Failing test `{test_name}` exercises this function.", 0.55))
    return [why[key] for key, _ in votes.most_common(1)]


# --- the "model" --------------------------------------------------------------


class HeuristicReviewer:
    provider = "heuristic"

    def __init__(self, model: str = "tests+lint", max_reports: int = 3):
        if model not in ("tests+lint", "tests-only"):
            raise ValueError(f"heuristic model must be 'tests+lint' or 'tests-only', not {model!r}")
        self.model = model
        self.use_lint = model == "tests+lint"
        self.max_reports = max_reports

    def cache_identity(self) -> dict:
        return {"provider": self.provider, "model": self.model, "max_reports": self.max_reports}

    def complete(self, system: str, messages: list[dict], tools: list[ToolSpec]) -> ModelTurn:
        available = {t.name for t in tools}
        calls = _history(messages)
        made = [name for name, _, _ in calls]

        if "report_bug" in made:
            return ModelTurn("Reported what I found.")
        if "run_tests" in available and "run_tests" not in made:
            return self._call(calls, [("run_tests", {})])
        if "list_files" in available and "list_files" not in made:
            return self._call(calls, [("list_files", {})])

        listing = next((result for name, _, result in calls if name == "list_files"), "")
        to_read = [(p, n) for p, n in _parse_listing(listing) if p.endswith(SOURCE_SUFFIXES)]
        if "read_file" in available and "read_file" not in made and to_read:
            reads = []
            for path, total in to_read:
                for start in range(1, max(total, 1) + 1, 250):
                    reads.append(("read_file", {"path": path, "start_line": start, "end_line": start + 249}))
            return self._call(calls, reads)

        files = _parse_reads(calls)
        hits: list[Hit] = []
        test_result = next((result for name, _, result in calls if name == "run_tests"), None)
        if test_result and not test_result.startswith("All "):
            language = "python" if any(p.endswith(".py") for p in files) else "javascript"
            hits = localize_failures(language, test_result, files)
        if not hits and self.use_lint:
            hits = lint(files)[: self.max_reports]
        if not hits:
            return ModelTurn("No bugs found.")
        reports = [
            ("report_bug", {"file": h.file, "start_line": h.start, "end_line": h.end,
                            "explanation": h.explanation, "confidence": h.confidence})
            for h in hits
        ]
        return self._call(calls, reports)

    @staticmethod
    def _call(history: list, calls: list[tuple[str, dict]]) -> ModelTurn:
        offset = len(history)
        return ModelTurn(
            text="",
            tool_calls=[ToolCall(id=f"h{offset + i}", name=name, arguments=args) for i, (name, args) in enumerate(calls)],
            usage=Usage(),
            stop_reason="tool_use",
        )
