"""L2′: redirect live harness dirs; T1: isolate PGN store from the real mount."""

from __future__ import annotations

import os
import pathlib

import pytest

# Hard-coded production paths — tests must never resolve or touch these.
_REAL_PGN_EXPORT = pathlib.Path(
    "/cursor/stores/store-ea8ab544-e41a-45a9-b269-002a0b3632b2/nabla/pgn"
)
_REAL_STORE_MOUNT = _REAL_PGN_EXPORT.parent.parent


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
    assert cfg.RUN_DIR == run_dir
    assert match_mod.ART_DIR == art_dir


@pytest.fixture(autouse=True)
def _isolate_registered_pgn_store(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch):
    """T1 / PL A: every test uses a tmp store mount; touching the real path fails.

    Sets ``NABLA_PGN_STORE_ROOT_TEST`` (honoured only with inject=1) to a
    per-test mount under ``tmp_path``. Monkeypatches resolvers so any attempt
    to resolve the hard-coded registered store path raises.
    """
    import harness.match as match_mod
    import run_harness as rh

    mount = tmp_path / "pgn_store_mount"
    mount.mkdir()
    monkeypatch.setenv(match_mod.HARNESS_TEST_INJECT_ENV, "1")
    monkeypatch.setenv(match_mod.PGN_STORE_ROOT_TEST_ENV, str(mount))
    # Clear any leftover export-dir override so resolve falls back to stand-in.
    monkeypatch.delenv(match_mod.PGN_EXPORT_DIR_ENV, raising=False)

    real_pgn = str(_REAL_PGN_EXPORT)
    real_mount = str(_REAL_STORE_MOUNT)
    standin = str(mount.resolve())

    def _forbid_real(path: pathlib.Path, via: str) -> None:
        text = str(pathlib.Path(path))
        # Compare against the constant strings even when the path does not exist.
        if text == real_pgn or text.startswith(real_mount + os.sep) or text == real_mount:
            if not text.startswith(standin):
                raise AssertionError(
                    f"test touched registered store path via {via}: {path} "
                    f"(set {match_mod.PGN_STORE_ROOT_TEST_ENV} to a tmp mount)"
                )

    orig_root = match_mod.registered_pgn_store_root
    orig_mount = match_mod.registered_store_mount
    orig_resolve = match_mod.resolve_pgn_export_dir
    orig_ensure = match_mod.ensure_pgn_export_ready

    def guarded_root() -> pathlib.Path:
        root = orig_root()
        _forbid_real(root, "registered_pgn_store_root")
        return root

    def guarded_mount() -> pathlib.Path:
        m = orig_mount()
        _forbid_real(m, "registered_store_mount")
        return m

    def guarded_resolve(override: pathlib.Path | None = None) -> pathlib.Path:
        dest = orig_resolve(override)
        _forbid_real(dest, "resolve_pgn_export_dir")
        return dest

    def guarded_ensure(*, registered: bool, export_dir: pathlib.Path | None = None):
        dest = orig_ensure(registered=registered, export_dir=export_dir)
        _forbid_real(dest, "ensure_pgn_export_ready")
        return dest

    monkeypatch.setattr(match_mod, "registered_pgn_store_root", guarded_root)
    monkeypatch.setattr(match_mod, "registered_store_mount", guarded_mount)
    monkeypatch.setattr(match_mod, "resolve_pgn_export_dir", guarded_resolve)
    monkeypatch.setattr(match_mod, "ensure_pgn_export_ready", guarded_ensure)
    monkeypatch.setattr(rh, "ensure_pgn_export_ready", guarded_ensure)

    def _real_files() -> set[pathlib.Path]:
        if not _REAL_STORE_MOUNT.exists():
            return set()
        return {p.resolve() for p in _REAL_STORE_MOUNT.rglob("*") if p.is_file()}

    before = _real_files()
    yield
    after = _real_files()
    created = after - before
    assert not created, f"tests created files on the real store mount: {created}"