"""Where things live on disk. Everything is relative to the repo root."""

from __future__ import annotations

import os
from pathlib import Path


def _find_root() -> Path:
    env = os.environ.get("BUGHUNT_ROOT")
    if env:
        return Path(env).resolve()
    # src/bughunt/paths.py -> repo root is two levels above the package
    return Path(__file__).resolve().parents[2]


ROOT = _find_root()
TARGETS_DIR = ROOT / "targets"
CASES_DIR = ROOT / "bench" / "cases"
PROMPTS_DIR = ROOT / "prompts"
CONFIGS_DIR = ROOT / "configs"
RESULTS_DIR = ROOT / "results"
REPORTS_DIR = ROOT / "reports"
CACHE_DIR = ROOT / ".cache"
