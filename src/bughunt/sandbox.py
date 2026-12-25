"""Run a target repo's tests in isolation.

Two backends:

* DockerSandbox: the real thing. No network, read-only mount, memory/CPU/pid
  limits, dropped capabilities, hard timeout.
* LocalSandbox: a subprocess on the host with a scrubbed environment and a
  timeout. Used when Docker isn't installed (my laptop, some CI runners).
  It still runs on a throwaway copy and never sees API keys, but it is not a
  security boundary, so only point it at code you trust.

Both force TZ=UTC so results don't depend on where the machine is.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from .paths import ROOT

log = logging.getLogger(__name__)

TEST_COMMANDS: dict[str, list[str]] = {
    "python": ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short", "--color=no"],
    "javascript": ["node", "--test", "--test-reporter=tap"],
}
IMAGES = {"python": "bughunt-python:latest", "javascript": "bughunt-node:latest"}
DOCKERFILES = {"python": "python.Dockerfile", "javascript": "node.Dockerfile"}

_ENV_PASSTHROUGH = (
    "PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT",
    "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE", "LANG", "LC_ALL",
)
_FIXED_ENV = {
    "TZ": "UTC",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONHASHSEED": "0",
    "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
    "NO_COLOR": "1",
    "FORCE_COLOR": "0",
    "NODE_NO_WARNINGS": "1",
}


@dataclass
class TestRun:
    exit_code: int
    passed: int
    failed: int
    output: str
    seconds: float
    timed_out: bool = False
    sandbox: str = "local"

    __test__ = False  # stop pytest from collecting this as a test class

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out


class Sandbox(Protocol):
    name: str

    def run_tests(self, workdir: Path, language: str) -> TestRun: ...


def clean_env() -> dict[str, str]:
    """Minimal environment for test processes: no API keys, no proxies, UTC clock."""
    env = {key: os.environ[key] for key in _ENV_PASSTHROUGH if key in os.environ}
    env.update(_FIXED_ENV)
    return env


# --- output parsing -----------------------------------------------------------

_PYTEST_COUNT = re.compile(r"(\d+) (passed|failed|errors?)\b")
_TAP_COUNT = re.compile(r"^# (pass|fail) (\d+)\s*$", re.MULTILINE)


def parse_counts(language: str, output: str) -> tuple[int, int]:
    """Return (passed, failed) from test runner output. Errors count as failures."""
    passed = failed = 0
    if language == "python":
        summary = [line for line in output.splitlines() if " in " in line and _PYTEST_COUNT.search(line)]
        for number, kind in _PYTEST_COUNT.findall(summary[-1] if summary else ""):
            if kind == "passed":
                passed += int(number)
            else:
                failed += int(number)
    else:
        for kind, number in _TAP_COUNT.findall(output):
            if kind == "pass":
                passed = int(number)
            else:
                failed = int(number)
    return passed, failed


def _tap_failures(output: str) -> str:
    """Keep only the `not ok` blocks of TAP output (with their YAML details)."""
    lines = output.splitlines()
    keep: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.lstrip().startswith("not ok"):
            indent = len(line) - len(line.lstrip())
            keep.append(line)
            i += 1
            while i < len(lines):
                nxt = lines[i]
                stripped = nxt.lstrip()
                nxt_indent = len(nxt) - len(stripped)
                if nxt_indent <= indent and (stripped.startswith(("ok ", "not ok", "# ", "1..")) or not stripped):
                    break
                keep.append(nxt)
                i += 1
            continue
        i += 1
    return "\n".join(keep)


def failure_excerpt(language: str, output: str) -> str:
    if language == "python":
        for marker in ("= FAILURES =", "= ERRORS ="):
            pos = output.find(marker)
            if pos != -1:
                start = output.rfind("\n", 0, pos) + 1
                return output[start:].strip()
        return output.strip()
    return _tap_failures(output).strip() or output.strip()


def format_for_agent(run: TestRun, language: str, limit: int = 6000) -> str:
    """Compact, model-friendly summary of a test run."""
    if run.timed_out:
        return f"Test run timed out after {run.seconds:.0f}s.\n" + run.output[-limit // 2:]
    if run.ok:
        return f"All {run.passed} tests passed ({run.seconds:.1f}s)."
    header = f"{run.failed} failed, {run.passed} passed (exit code {run.exit_code}, {run.seconds:.1f}s)."
    body = failure_excerpt(language, run.output)
    if len(body) > limit:
        body = body[:limit] + f"\n... [truncated {len(body) - limit} characters]"
    return header + "\n\n" + body


def _relativize(output: str, workdir: Path) -> str:
    """Strip absolute workspace paths so the agent sees repo-relative ones."""
    native = str(workdir.resolve())
    posix = workdir.resolve().as_posix()
    prefixes = [f"file:///{posix.lstrip('/')}/", f"{posix}/", f"{native}{os.sep}", "/work/"]
    if os.sep == "\\":
        # node's TAP reporter writes Windows paths inside quoted YAML, backslashes doubled
        prefixes.append(native.replace("\\", "\\\\") + "\\\\")
    for prefix in prefixes:
        output = output.replace(prefix, "")
    return output


# --- backends -----------------------------------------------------------------


class LocalSandbox:
    name = "local"

    def __init__(self, timeout: float = 60.0):
        self.timeout = timeout

    def _command(self, language: str) -> list[str]:
        cmd = list(TEST_COMMANDS[language])
        if language == "python":
            cmd[0] = sys.executable
        else:
            node = shutil.which("node")
            if node is None:
                raise RuntimeError("node is not installed; it is needed for JavaScript targets")
            cmd[0] = node
        return cmd

    def run_tests(self, workdir: Path, language: str) -> TestRun:
        with tempfile.TemporaryDirectory(prefix="bughunt-run-") as tmp:
            run_dir = Path(tmp) / "repo"
            shutil.copytree(workdir, run_dir)
            start = time.perf_counter()
            try:
                proc = subprocess.run(
                    self._command(language),
                    cwd=run_dir,
                    env=clean_env(),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=self.timeout,
                )
            except subprocess.TimeoutExpired as exc:
                out = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
                return TestRun(-1, 0, 0, _relativize(out, run_dir), self.timeout, timed_out=True, sandbox=self.name)
            seconds = time.perf_counter() - start
            output = _relativize(proc.stdout + proc.stderr, run_dir)
        passed, failed = parse_counts(language, output)
        return TestRun(proc.returncode, passed, failed, output, seconds, sandbox=self.name)


class DockerSandbox:
    name = "docker"

    def __init__(self, timeout: float = 60.0, memory: str = "512m", cpus: str = "1"):
        self.timeout = timeout
        self.memory = memory
        self.cpus = cpus

    def command(self, workdir: Path, language: str, container: str) -> list[str]:
        env_flags: list[str] = []
        for key, value in _FIXED_ENV.items():
            env_flags += ["-e", f"{key}={value}"]
        return [
            "docker", "run", "--rm",
            "--name", container,
            "--network", "none",
            "--memory", self.memory,
            "--cpus", self.cpus,
            "--pids-limit", "128",
            "--read-only",
            "--tmpfs", "/tmp:rw,size=64m",
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges",
            "--mount", f"type=bind,source={workdir.resolve()},target=/work,readonly",
            "-w", "/work",
            *env_flags,
            IMAGES[language],
            *TEST_COMMANDS[language],
        ]

    def run_tests(self, workdir: Path, language: str) -> TestRun:
        container = f"bughunt-{uuid.uuid4().hex[:12]}"
        start = time.perf_counter()
        try:
            proc = subprocess.run(
                self.command(workdir, language, container),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout,
            )
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "rm", "-f", container], capture_output=True)
            return TestRun(-1, 0, 0, "", self.timeout, timed_out=True, sandbox=self.name)
        seconds = time.perf_counter() - start
        output = _relativize(proc.stdout + proc.stderr, workdir)
        passed, failed = parse_counts(language, output)
        return TestRun(proc.returncode, passed, failed, output, seconds, sandbox=self.name)


@lru_cache(maxsize=1)
def docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        proc = subprocess.run(["docker", "info"], capture_output=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


def docker_images_present() -> bool:
    for image in IMAGES.values():
        proc = subprocess.run(["docker", "image", "inspect", image], capture_output=True)
        if proc.returncode != 0:
            return False
    return True


def build_images(context: Path = ROOT / "sandbox") -> None:
    for language, dockerfile in DOCKERFILES.items():
        subprocess.run(
            ["docker", "build", "-t", IMAGES[language], "-f", str(context / dockerfile), str(context)],
            check=True,
        )


def make_sandbox(kind: str = "auto", timeout: float = 60.0) -> Sandbox:
    if kind == "local":
        return LocalSandbox(timeout)
    if kind == "docker":
        if not docker_available():
            raise RuntimeError("Docker was requested but `docker info` failed. Is the daemon running?")
        return DockerSandbox(timeout)
    if kind == "auto":
        if docker_available() and docker_images_present():
            return DockerSandbox(timeout)
        log.warning("Docker sandbox unavailable (no daemon or images); falling back to the local sandbox.")
        return LocalSandbox(timeout)
    raise ValueError(f"unknown sandbox kind: {kind!r}")
