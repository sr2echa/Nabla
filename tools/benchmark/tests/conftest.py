"""L2′: redirect live harness output dirs to tmp for every pytest session/test."""

from __future__ import annotations

import pathlib

import pytest


@pytest.fixture(autouse=True)
def _redirect_harness_live_dirs(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch):
    """No test may write into benchmarks/harness/runs/ or artifacts/."""
    import harness.check_book_disjoint as cbd
    import harness.config as cfg
    import harness.match as match_mod
    import run_harness as rh

    run_dir = tmp_path / "runs"
    art_dir = tmp_path / "artifacts"
    scratch = tmp_path / "scratch"
    run_dir.mkdir()
    art_dir.mkdir()
    scratch.mkdir()
    monkeypatch.setattr(cfg, "RUN_DIR", run_dir)
    monkeypatch.setattr(cfg, "ART_DIR", art_dir)
    monkeypatch.setattr(match_mod, "RUN_DIR", run_dir)
    monkeypatch.setattr(match_mod, "ART_DIR", art_dir)
    monkeypatch.setattr(rh, "RUN_DIR", run_dir)
    monkeypatch.setattr(rh, "ART_DIR", art_dir)
    monkeypatch.setattr(cbd, "OUT_PATH", scratch / "book_disjoint_check.json")
    yield
    # After each test: live tree must remain untouched by this fixture's targets.
    root = pathlib.Path(__file__).resolve().parents[3]
    live_runs = root / "benchmarks" / "harness" / "runs"
    live_art = root / "benchmarks" / "harness" / "artifacts"
    # Fixture itself never points writers at live dirs; leftover detection is
    # optional and done in test_gsprt.main() for the non-pytest entrypoint.
    assert cfg.RUN_DIR == run_dir
    assert match_mod.ART_DIR == art_dir
    _ = live_runs, live_art
