"""The agent's tools.

Everything here is read-only and confined to the working copy of the target
repo. The model never gets a shell: the only way to execute code is
run_tests, which goes through the sandbox.

Guardrails live here rather than in the loop:
  * paths are resolved and must stay inside the repo root
  * arguments are checked against the schema (with light coercion, because
    small models love to send "12" for an integer)
  * every result is size-capped so one tool call can't blow the context
  * repeated identical calls are flagged so the model notices it's looping
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from .sandbox import Sandbox, TestRun, format_for_agent

SKIP_DIRS = {"__pycache__", "node_modules", ".git", ".pytest_cache", ".venv", "venv"}


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict


@dataclass
class Finding:
    file: str
    start_line: int
    end_line: int
    explanation: str
    confidence: float

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ToolResult:
    content: str
    is_error: bool = False


class ToolError(Exception):
    """Bad arguments or an impossible request. Sent back to the model as an error."""


@dataclass(frozen=True)
class ToolLimits:
    max_read_lines: int = 250
    max_search_hits: int = 60
    max_list_entries: int = 400
    max_result_chars: int = 12_000
    max_test_output_chars: int = 6_000
    max_findings: int = 5


def _obj(properties: dict, required: Sequence[str] = ()) -> dict:
    return {"type": "object", "properties": properties, "required": list(required)}


SPECS: dict[str, ToolSpec] = {
    "list_files": ToolSpec(
        "list_files",
        "List files in the repository (or a sub-directory) with their line counts. "
        "Hidden folders, caches and node_modules are skipped.",
        _obj(
            {
                "path": {"type": "string", "description": "Directory relative to the repo root. Defaults to the root."},
                "pattern": {"type": "string", "description": "Optional glob on the file name, e.g. '*.py'."},
            }
        ),
    ),
    "read_file": ToolSpec(
        "read_file",
        "Read a text file with line numbers. For long files pass start_line/end_line "
        "(at most 250 lines per call).",
        _obj(
            {
                "path": {"type": "string", "description": "File path relative to the repo root."},
                "start_line": {"type": "integer", "minimum": 1, "description": "First line to show (1-based)."},
                "end_line": {"type": "integer", "minimum": 1, "description": "Last line to show (inclusive)."},
            },
            ["path"],
        ),
    ),
    "search": ToolSpec(
        "search",
        "Search file contents line by line, like grep. Returns `path:line: text` for each match.",
        _obj(
            {
                "pattern": {"type": "string", "description": "Text to look for (a regex if regex=true)."},
                "regex": {"type": "boolean", "description": "Treat pattern as a Python regular expression. Default false."},
                "ignore_case": {"type": "boolean", "description": "Case-insensitive match. Default false."},
                "path": {"type": "string", "description": "Limit the search to this file or directory."},
                "glob": {"type": "string", "description": "Only search files whose name matches, e.g. '*.js'."},
            },
            ["pattern"],
        ),
    ),
    "run_tests": ToolSpec(
        "run_tests",
        "Run the repository's test suite in a sandbox (no network, time limit). "
        "Returns pass/fail counts and the details of failing tests.",
        _obj({}),
    ),
    "report_bug": ToolSpec(
        "report_bug",
        "Report one bug. Use the smallest line range that contains the faulty code. "
        "Call it once per distinct bug.",
        _obj(
            {
                "file": {"type": "string", "description": "File path relative to the repo root."},
                "start_line": {"type": "integer", "minimum": 1},
                "end_line": {"type": "integer", "minimum": 1},
                "explanation": {"type": "string", "description": "What is wrong and what goes wrong at runtime."},
                "confidence": {"type": "number", "minimum": 0, "maximum": 1, "description": "0 to 1."},
            },
            ["file", "start_line", "end_line", "explanation", "confidence"],
        ),
    ),
}
ALL_TOOLS: tuple[str, ...] = tuple(SPECS)


def _coerce(name: str, value, schema: dict):
    kind = schema.get("type")
    if kind == "string":
        if not isinstance(value, str):
            raise ToolError(f"{name} must be a string")
        return value
    if kind == "boolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.lower() in ("true", "false"):
            return value.lower() == "true"
        raise ToolError(f"{name} must be true or false")
    if kind in ("integer", "number"):
        if isinstance(value, bool):
            raise ToolError(f"{name} must be a number")
        if isinstance(value, str):
            try:
                value = float(value) if kind == "number" else int(value.strip())
            except ValueError:
                raise ToolError(f"{name} must be a number") from None
        if kind == "integer":
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            if not isinstance(value, int):
                raise ToolError(f"{name} must be an integer")
        elif not isinstance(value, (int, float)):
            raise ToolError(f"{name} must be a number")
        if "minimum" in schema and value < schema["minimum"]:
            raise ToolError(f"{name} must be >= {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            raise ToolError(f"{name} must be <= {schema['maximum']}")
        return value
    return value


def validate_args(spec: ToolSpec, arguments: dict | None) -> dict:
    """Check arguments against the tool's schema. Unknown keys are dropped."""
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise ToolError("arguments must be a JSON object")
    props = spec.parameters.get("properties", {})
    missing = [key for key in spec.parameters.get("required", []) if arguments.get(key) in (None, "")]
    if missing:
        raise ToolError(f"missing required argument(s): {', '.join(missing)}")
    return {key: _coerce(key, value, props[key]) for key, value in arguments.items() if key in props and value is not None}


def _cap(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [output truncated, {len(text) - limit} more characters]"


class ToolBox:
    """Executes tool calls against one working copy and keeps the findings."""

    def __init__(
        self,
        root: Path,
        language: str,
        sandbox: Sandbox | None = None,
        enabled: Iterable[str] = ALL_TOOLS,
        limits: ToolLimits | None = None,
    ):
        self.root = Path(root).resolve()
        self.language = language
        self.sandbox = sandbox
        self.enabled = tuple(enabled)
        self.limits = limits or ToolLimits()
        unknown = set(self.enabled) - set(SPECS)
        if unknown:
            raise ValueError(f"unknown tools: {', '.join(sorted(unknown))}")
        if "run_tests" in self.enabled and sandbox is None:
            raise ValueError("run_tests needs a sandbox")
        self.findings: list[Finding] = []
        self.last_test_run: TestRun | None = None
        self.calls = 0
        self._test_summary: str | None = None
        self._seen: dict[str, int] = {}

    @property
    def specs(self) -> list[ToolSpec]:
        return [SPECS[name] for name in self.enabled]

    def execute(self, name: str, arguments: dict | None) -> ToolResult:
        self.calls += 1
        if name not in self.enabled:
            return ToolResult(f"Error: unknown tool {name!r}. Available tools: {', '.join(self.enabled)}.", True)
        try:
            args = validate_args(SPECS[name], arguments)
            content = getattr(self, f"_{name}")(**args)
        except ToolError as exc:
            return ToolResult(f"Error: {exc}", True)

        if name != "report_bug":
            signature = name + json.dumps(args, sort_keys=True)
            if signature in self._seen:
                content = f"[Identical to call #{self._seen[signature]}; the result has not changed.]\n{content}"
            else:
                self._seen[signature] = self.calls
        return ToolResult(_cap(content, self.limits.max_result_chars))

    # --- helpers ----------------------------------------------------------------

    def _resolve(self, path: str | None) -> Path:
        raw = (path or ".").strip().replace("\\", "/")
        if raw in ("", ".", "./"):
            return self.root
        if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
            raise ToolError("use a path relative to the repository root")
        candidate = (self.root / raw).resolve()
        if not candidate.is_relative_to(self.root):
            raise ToolError("path is outside the repository")
        if not candidate.exists():
            raise ToolError(f"{raw} does not exist")
        return candidate

    def _rel(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix() or "."

    def _walk(self, base: Path, pattern: str | None = None) -> Iterator[Path]:
        if base.is_file():
            yield base
            return
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
            for filename in sorted(filenames):
                if filename.startswith(".") or filename.endswith(".pyc"):
                    continue
                if pattern and not fnmatch.fnmatch(filename, pattern):
                    continue
                yield Path(dirpath) / filename

    @staticmethod
    def _read_text(path: Path) -> str:
        data = path.read_bytes()
        if b"\0" in data[:2048]:
            raise ToolError(f"{path.name} looks like a binary file")
        return data.decode("utf-8", errors="replace").replace("\r\n", "\n")

    # --- tools ------------------------------------------------------------------

    def _list_files(self, path: str = ".", pattern: str | None = None) -> str:
        base = self._resolve(path)
        entries = []
        for file in self._walk(base, pattern):
            try:
                count = self._read_text(file).count("\n")
            except ToolError:
                count = 0
            entries.append(f"{self._rel(file)} ({count} lines)")
        if not entries:
            return "No files match."
        extra = len(entries) - self.limits.max_list_entries
        listing = "\n".join(entries[: self.limits.max_list_entries])
        return listing + (f"\n[{extra} more files not shown]" if extra > 0 else "")

    def _read_file(self, path: str, start_line: int = 1, end_line: int | None = None) -> str:
        file = self._resolve(path)
        if file.is_dir():
            raise ToolError(f"{path} is a directory; use list_files")
        lines = self._read_text(file).split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        total = len(lines)
        if total == 0:
            return f"{self._rel(file)} is empty."
        if start_line > total:
            raise ToolError(f"start_line {start_line} is past the end of the file ({total} lines)")
        last = min(end_line or total, total, start_line + self.limits.max_read_lines - 1)
        if last < start_line:
            raise ToolError("end_line must be >= start_line")
        body = "\n".join(f"{n:>4}| {lines[n - 1]}" for n in range(start_line, last + 1))
        out = f"{self._rel(file)} (lines {start_line}-{last} of {total})\n{body}"
        if last < total and (end_line is None or end_line > last):
            out += f"\n[more below; call read_file with start_line={last + 1}]"
        return out

    def _search(
        self,
        pattern: str,
        regex: bool = False,
        ignore_case: bool = False,
        path: str = ".",
        glob: str | None = None,
    ) -> str:
        flags = re.IGNORECASE if ignore_case else 0
        try:
            compiled = re.compile(pattern if regex else re.escape(pattern), flags)
        except re.error as exc:
            raise ToolError(f"invalid regex: {exc}") from None
        hits: list[str] = []
        total = 0
        for file in self._walk(self._resolve(path), glob):
            try:
                text = self._read_text(file)
            except ToolError:
                continue
            for number, line in enumerate(text.split("\n"), start=1):
                if compiled.search(line):
                    total += 1
                    if len(hits) < self.limits.max_search_hits:
                        hits.append(f"{self._rel(file)}:{number}: {line.strip()[:200]}")
        if not hits:
            return "No matches."
        note = f"\n[showing {len(hits)} of {total} matches]" if total > len(hits) else ""
        return "\n".join(hits) + note

    def _run_tests(self) -> str:
        if self._test_summary is None:
            assert self.sandbox is not None
            run = self.sandbox.run_tests(self.root, self.language)
            self.last_test_run = run
            self._test_summary = format_for_agent(run, self.language, self.limits.max_test_output_chars)
        return self._test_summary

    def _report_bug(self, file: str, start_line: int, end_line: int, explanation: str, confidence: float) -> str:
        if len(self.findings) >= self.limits.max_findings:
            raise ToolError(f"at most {self.limits.max_findings} findings per review")
        path = self._resolve(file)
        if not path.is_file():
            raise ToolError(f"{file} is not a file")
        total = self._read_text(path).count("\n") + 1
        if end_line < start_line:
            start_line, end_line = end_line, start_line
        if start_line > total:
            raise ToolError(f"{file} only has {total} lines")
        if not explanation.strip():
            raise ToolError("explanation must not be empty")
        finding = Finding(self._rel(path), start_line, min(end_line, total), explanation.strip(), float(confidence))
        self.findings.append(finding)
        return f"Recorded finding #{len(self.findings)}: {finding.file}:{finding.start_line}-{finding.end_line}."
