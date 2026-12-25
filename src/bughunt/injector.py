"""Turn a case into a working copy of the target repo with the bug applied.

The copy lives in a temp directory so the agent never sees the catalog, git
history or anything else that could give the answer away.
"""

from __future__ import annotations

import difflib
import shutil
import tempfile
from pathlib import Path

from .cases import Case, patch_span
from .paths import TARGETS_DIR

IGNORED = shutil.ignore_patterns("__pycache__", ".pytest_cache", "node_modules", "*.pyc", ".DS_Store")


def materialize(case: Case, dest: Path | None = None, targets_dir: Path = TARGETS_DIR) -> Path:
    """Copy the clean repo to `dest` (a fresh temp dir by default) and apply the patch."""
    source_repo = targets_dir / case.repo
    if dest is None:
        dest = Path(tempfile.mkdtemp(prefix="bughunt-")) / case.repo
    shutil.copytree(source_repo, dest, ignore=IGNORED)

    if case.patch is not None:
        target = dest / case.patch.file
        patched, _ = patch_span(target.read_text(encoding="utf-8"), case.patch)
        target.write_text(patched, encoding="utf-8", newline="\n")
    return dest


def cleanup(workdir: Path) -> None:
    """Remove a working copy made by materialize() (its parent temp dir too)."""
    parent = workdir.parent
    shutil.rmtree(parent if parent.name.startswith("bughunt-") else workdir, ignore_errors=True)


def case_diff(case: Case, targets_dir: Path = TARGETS_DIR) -> str:
    """Unified diff of the planted change. Handy for the CLI and the UI."""
    if case.patch is None:
        return ""
    path = targets_dir / case.repo / case.patch.file
    before = path.read_text(encoding="utf-8")
    after, _ = patch_span(before, case.patch)
    return "".join(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile=f"a/{case.patch.file}",
            tofile=f"b/{case.patch.file}",
        )
    )
