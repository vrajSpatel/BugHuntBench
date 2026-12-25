import shutil
from pathlib import Path

import pytest

from bughunt.cases import Case, load_cases
from bughunt.sandbox import TestRun

HAS_NODE = shutil.which("node") is not None


@pytest.fixture(scope="session")
def all_cases() -> list[Case]:
    return load_cases()


@pytest.fixture
def case_by_id(all_cases):
    by_id = {c.id: c for c in all_cases}
    return lambda case_id: by_id[case_id]


@pytest.fixture
def tiny_repo(tmp_path) -> Path:
    """A three-file repo for tool tests."""
    root = tmp_path / "repo"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "core.py").write_text(
        "def add(a, b):\n    return a + b\n\n\ndef div(a, b):\n    return a // b\n", encoding="utf-8"
    )
    (root / "pkg" / "util.js").write_text("export const twice = (x) => x * 2;\n", encoding="utf-8")
    (root / "README.md").write_text("# tiny\n", encoding="utf-8")
    (root / "__pycache__").mkdir()
    (root / "__pycache__" / "junk.pyc").write_bytes(b"\0\0")
    (root / ".git").mkdir()
    (root / ".git" / "HEAD").write_text("ref", encoding="utf-8")
    return root


class FakeSandbox:
    name = "fake"

    def __init__(self, run: TestRun | None = None):
        self.calls = 0
        self.run = run or TestRun(1, 4, 1, "FAILED tests/test_x.py::test_y - assert 1 == 2\n1 failed, 4 passed in 0.1s", 0.1)

    def run_tests(self, workdir, language):
        self.calls += 1
        return self.run


@pytest.fixture
def fake_sandbox():
    return FakeSandbox()
