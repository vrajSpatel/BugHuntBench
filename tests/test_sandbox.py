import os
import shutil
from pathlib import Path

import pytest

from bughunt.injector import cleanup, materialize
from bughunt.sandbox import (
    DockerSandbox,
    LocalSandbox,
    TestRun,
    _relativize,
    clean_env,
    docker_available,
    docker_images_present,
    failure_excerpt,
    format_for_agent,
    parse_counts,
)

from .conftest import HAS_NODE

PYTEST_OUT = """\
..F.
=================================== FAILURES ===================================
_________________________________ test_fill ___________________________________
tests/test_reports.py:44: in test_fill
    assert fill_rate(3, 4) == 0.75
E   assert 0 == 0.75
=========================== short test summary info ============================
FAILED tests/test_reports.py::test_fill - assert 0 == 0.75
1 failed, 52 passed in 0.31s
"""

TAP_OUT = """\
TAP version 13
ok 1 - a
not ok 2 - addBusinessDays skips weekends
  ---
  duration_ms: 1.2
  location: 'test/dates.test.js:27:1'
  error: |-
    Expected values to be strictly equal
  ...
ok 3 - c
1..3
# tests 3
# pass 2
# fail 1
"""


def test_parse_counts():
    assert parse_counts("python", PYTEST_OUT) == (52, 1)
    assert parse_counts("python", "3 passed, 1 error in 0.2s") == (3, 1)
    assert parse_counts("javascript", TAP_OUT) == (2, 1)


def test_failure_excerpt_keeps_only_failures():
    assert failure_excerpt("python", PYTEST_OUT).startswith("====")
    tap = failure_excerpt("javascript", TAP_OUT)
    assert "not ok 2" in tap and "ok 1 - a" not in tap and "ok 3" not in tap


def test_format_for_agent():
    assert format_for_agent(TestRun(0, 10, 0, "", 0.5), "python") == "All 10 tests passed (0.5s)."
    text = format_for_agent(TestRun(1, 52, 1, PYTEST_OUT, 0.3), "python", limit=60)
    assert text.startswith("1 failed, 52 passed") and "[truncated" in text
    assert "timed out" in format_for_agent(TestRun(-1, 0, 0, "", 60, timed_out=True), "python")


def test_relativize_strips_workdir_in_every_spelling(tmp_path):
    native = str(tmp_path.resolve())
    lines = [
        f"{tmp_path.resolve().as_posix()}/src/a.js:3",
        f"{native}{os.sep}src{os.sep}b.js:4",
        "/work/tests/test_d.py:6",
    ]
    if os.sep == "\\":
        # what node's TAP reporter prints on Windows
        lines.append("location: '" + native.replace("\\", "\\\\") + "\\\\test\\\\c.test.js:5:1'")
    cleaned = _relativize("\n".join(lines), tmp_path)
    assert native not in cleaned
    assert "src/a.js:3" in cleaned and "/work/" not in cleaned
    if os.sep == "\\":
        assert "location: 'test\\\\c.test.js:5:1'" in cleaned


def test_clean_env_drops_secrets(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret")
    monkeypatch.setenv("GEMINI_API_KEY", "secret")
    env = clean_env()
    assert "ANTHROPIC_API_KEY" not in env and "GEMINI_API_KEY" not in env
    assert env["TZ"] == "UTC"


def test_docker_command_is_locked_down(tmp_path):
    cmd = DockerSandbox().command(tmp_path, "python", "bughunt-test")
    joined = " ".join(cmd)
    assert "--network none" in joined
    assert "--read-only" in cmd and "--cap-drop" in cmd
    assert f"source={tmp_path.resolve()},target=/work,readonly" in joined
    assert cmd[cmd.index("bughunt-python:latest") + 1:][:3] == ["python", "-m", "pytest"]


def _write_project(root: Path, body: str) -> Path:
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "test_x.py").write_text(body, encoding="utf-8")
    return root


def test_local_sandbox_runs_pytest(tmp_path):
    ok = _write_project(tmp_path / "ok", "def test_a():\n    assert 1 + 1 == 2\n")
    bad = _write_project(tmp_path / "bad", "def test_a():\n    assert 1 + 1 == 3\n")
    box = LocalSandbox(timeout=60)
    assert box.run_tests(ok, "python").ok
    run = box.run_tests(bad, "python")
    assert not run.ok and run.failed == 1
    assert str(tmp_path) not in run.output  # paths are made relative


def test_local_sandbox_does_not_leak_api_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-leak")
    project = _write_project(
        tmp_path / "p", "import os\n\ndef test_env():\n    assert 'ANTHROPIC_API_KEY' not in os.environ\n"
    )
    assert LocalSandbox().run_tests(project, "python").ok


def test_local_sandbox_timeout(tmp_path):
    project = _write_project(tmp_path / "slow", "import time\n\ndef test_slow():\n    time.sleep(30)\n")
    run = LocalSandbox(timeout=2).run_tests(project, "python")
    assert run.timed_out and not run.ok


def test_local_sandbox_leaves_the_workdir_untouched(case_by_id):
    workdir = materialize(case_by_id("clean-inv-1"))
    try:
        before = sorted(p.relative_to(workdir) for p in workdir.rglob("*"))
        assert LocalSandbox().run_tests(workdir, "python").ok
        assert sorted(p.relative_to(workdir) for p in workdir.rglob("*")) == before
    finally:
        cleanup(workdir)


@pytest.mark.skipif(not HAS_NODE, reason="node is not installed")
def test_local_sandbox_runs_node_tests(case_by_id):
    workdir = materialize(case_by_id("js-05"))
    try:
        run = LocalSandbox().run_tests(workdir, "javascript")
    finally:
        cleanup(workdir)
    assert not run.ok and run.failed == 3 and run.passed == 22


@pytest.mark.docker
@pytest.mark.skipif(not (shutil.which("docker") and docker_available() and docker_images_present()),
                    reason="needs Docker and `bughunt sandbox build`")
@pytest.mark.parametrize("case_id, should_pass", [("clean-inv-1", True), ("inv-15", False), ("clean-js-1", True), ("js-01", False)])
def test_docker_sandbox_end_to_end(case_by_id, case_id, should_pass):
    case = case_by_id(case_id)
    workdir = materialize(case)
    try:
        run = DockerSandbox(timeout=120).run_tests(workdir, case.language)
    finally:
        cleanup(workdir)
    assert run.ok is should_pass, run.output[-2000:]
