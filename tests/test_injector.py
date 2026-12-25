from bughunt.injector import case_diff, cleanup, materialize
from bughunt.paths import TARGETS_DIR


def test_materialize_applies_the_patch_without_touching_the_original(case_by_id, tmp_path):
    case = case_by_id("inv-15")
    workdir = materialize(case, tmp_path / "copy")
    patched = (workdir / "inventory" / "api.py").read_text(encoding="utf-8")
    original = (TARGETS_DIR / "inventory" / "inventory" / "api.py").read_text(encoding="utf-8")
    assert "return Response(200, product.to_dict())" in patched
    assert "return Response(201, product.to_dict())" in original
    assert patched.splitlines()[case.lines[0] - 1].strip() == "return Response(200, product.to_dict())"


def test_materialize_copies_no_caches(case_by_id, tmp_path):
    workdir = materialize(case_by_id("clean-inv-1"), tmp_path / "copy")
    assert not list(workdir.rglob("__pycache__"))
    assert (workdir / "tests" / "test_api.py").exists()


def test_default_destination_is_a_temp_dir_that_cleanup_removes(case_by_id):
    workdir = materialize(case_by_id("js-03"))
    assert workdir.exists() and workdir.parent.name.startswith("bughunt-")
    cleanup(workdir)
    assert not workdir.parent.exists()


def test_case_diff_shows_the_change(case_by_id):
    diff = case_diff(case_by_id("js-01"))
    assert "-  while (added < days) {" in diff
    assert "+  while (added <= days) {" in diff
    assert case_diff(case_by_id("clean-js-1")) == ""
