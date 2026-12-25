"""Smoke test for the Streamlit viewer. Skipped unless the [ui] extra is installed."""

import pytest

pytest.importorskip("streamlit")

from streamlit.testing.v1 import AppTest  # noqa: E402

from bughunt.cases import select_cases  # noqa: E402
from bughunt.config import config_from_dict  # noqa: E402
from bughunt.paths import ROOT  # noqa: E402
from bughunt.runner import run_eval  # noqa: E402

APP = str(ROOT / "ui" / "app.py")


def test_app_without_results_says_how_to_get_some(tmp_path, monkeypatch):
    monkeypatch.setattr("bughunt.paths.RESULTS_DIR", tmp_path)
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert any("No results" in box.value for box in at.info)


def test_app_renders_a_run(all_cases, tmp_path, monkeypatch):
    # lint only: no run_tests tool, so no sandbox and no node needed
    cfg = config_from_dict({"name": "smoke", "agent": {"tools": ["list_files", "read_file", "search", "report_bug"]}})
    run_eval(cfg, select_cases(all_cases, ["inv-12", "clean-inv-1"]), out_dir=tmp_path)
    monkeypatch.setattr("bughunt.paths.RESULTS_DIR", tmp_path)

    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert at.selectbox[0].value == "smoke"
    assert at.subheader[0].value == "clean-inv-1"  # cases are listed alphabetically

    at.selectbox[2].set_value("inv-12").run()
    assert not at.exception
    assert at.subheader[0].value == "inv-12"
    assert any("caught" in md.value for md in at.markdown)
