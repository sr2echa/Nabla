"""L2′: redirect live harness dirs; T1/M2: isolate PGN store from the real mount."""

from __future__ import annotations

import os
import pathlib
import sys

import pytest

# Hard-coded production path strings — tests must never resolve or touch these.
# Compared as literal prefixes; the real mount is never stat'd or rglob'd.
_REAL_PGN_EXPORT = (
    "/cursor/stores/store-ea8ab544-e41a-45a9-b269-002a0b3632b2/nabla/pgn"
)
_REAL_STORE_MOUNT = "/cursor/stores/store-ea8ab544-e41a-45a9-b269-002a0b3632b2"

_SESSION_VIOLATIONS: list[str] = []
_AUDIT_HOOK_INSTALLED = False


def _is_real_store_path(path: object) -> bool:
    text = os.fspath(path) if not isinstance(path, str) else path
    text = os.path.normpath(os.path.expanduser(text))
    if text == _REAL_PGN_EXPORT or text == _REAL_STORE_MOUNT:
        return True
    return text.startswith(_REAL_STORE_MOUNT + os.sep)


_AUDIT_PATH_EVENTS = frozenset(
    {
        "open",
        "os.stat",
        "os.lstat",
        "os.listdir",
        "os.scandir",
        "os.mkdir",
        "os.makedirs",
        "os.remove",
        "os.unlink",
        "os.rmdir",
        "os.access",
        "os.rename",
    }
)


def _audit_store_guard(event: str, args: tuple) -> None:
    """M-b: process-wide audit hook — any FS touch under the registered store fails."""
    if event not in _AUDIT_PATH_EVENTS or not args:
        return
    candidates: list[object] = []
    if event == "os.rename":
        candidates.extend(args[:2])
    else:
        candidates.append(args[0])
    for path in candidates:
        if path is None:
            continue
        try:
            if _is_real_store_path(path):
                msg = f"audit:{event}:{path}"
                _SESSION_VIOLATIONS.append(msg)
                raise RuntimeError(
                    "session store guard: FS touch of registered path via "
                    f"{event}: {path}"
                )
        except (TypeError, ValueError):
            continue


def pytest_configure(config: pytest.Config) -> None:
    """Install the store audit hook as early as possible (session start)."""
    global _AUDIT_HOOK_INSTALLED
    if not _AUDIT_HOOK_INSTALLED:
        sys.addaudithook(_audit_store_guard)
        _AUDIT_HOOK_INSTALLED = True


@pytest.fixture(scope="session", autouse=True)
def _session_forbid_real_pgn_store():
    """M2/M-b: any real-store resolution/touch fails the whole session."""
    yield
    if _SESSION_VIOLATIONS:
        pytest.exit(
            "session store guard: tests resolved/touched the registered path:\n  "
            + "\n  ".join(_SESSION_VIOLATIONS),
            returncode=1,
        )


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
    """T1/M1/M2: every test uses a tmp store; real path resolution fails the session.

    Sets module-level ``_STORE_ROOT_OVERRIDE`` and ``DEFAULT_PGN_EXPORT_DIR`` via
    monkeypatch (never env vars). Guards resolvers so any real registered path
    string fails immediately and is recorded for the session finalizer.
    """
    import harness.match as match_mod
    import run_harness as rh

    mount = tmp_path / "pgn_store_mount"
    mount.mkdir()
    standin_pgn = mount / "nabla" / "pgn"
    # Module-level override only — production never reads env for the store root.
    monkeypatch.setattr(match_mod, "_STORE_ROOT_OVERRIDE", mount)
    monkeypatch.setattr(match_mod, "DEFAULT_PGN_EXPORT_DIR", standin_pgn)
    # Clear any leftover export-dir env so unregistered tests stay explicit.
    monkeypatch.delenv(match_mod.PGN_EXPORT_DIR_ENV, raising=False)
    # Inject remains available for run_match(inject=…) — not a store override.
    monkeypatch.setenv(match_mod.HARNESS_TEST_INJECT_ENV, "1")

    standin = str(mount.resolve())

    def _forbid_real(path: pathlib.Path, via: str) -> None:
        text = str(pathlib.Path(path))
        if _is_real_store_path(text) and not text.startswith(standin):
            msg = f"test touched registered store path via {via}: {path}"
            _SESSION_VIOLATIONS.append(msg)
            raise AssertionError(msg)

    orig_root = match_mod.registered_pgn_store_root
    orig_mount = match_mod.registered_store_mount
    orig_resolve = match_mod.resolve_pgn_export_dir
    orig_ensure = match_mod.ensure_pgn_export_ready
    orig_compress = match_mod.compress_cull

    def guarded_root() -> pathlib.Path:
        root = orig_root()
        _forbid_real(root, "registered_pgn_store_root")
        return root

    def guarded_mount() -> pathlib.Path:
        m = orig_mount()
        _forbid_real(m, "registered_store_mount")
        return m

    def guarded_resolve(override: pathlib.Path | None = None):
        dest = orig_resolve(override)
        if dest is not None:
            _forbid_real(dest, "resolve_pgn_export_dir")
        return dest

    def guarded_ensure(*, registered: bool, export_dir: pathlib.Path | None = None):
        dest = orig_ensure(registered=registered, export_dir=export_dir)
        _forbid_real(dest, "ensure_pgn_export_ready")
        return dest

    def guarded_compress(path, kind, **kwargs):  # noqa: ANN001, ANN003
        meta = orig_compress(path, kind, **kwargs)
        exported = meta.get("pgn_export") if meta else None
        if exported:
            _forbid_real(pathlib.Path(exported), "compress_cull.pgn_export")
        return meta

    monkeypatch.setattr(match_mod, "registered_pgn_store_root", guarded_root)
    monkeypatch.setattr(match_mod, "registered_store_mount", guarded_mount)
    monkeypatch.setattr(match_mod, "resolve_pgn_export_dir", guarded_resolve)
    monkeypatch.setattr(match_mod, "ensure_pgn_export_ready", guarded_ensure)
    monkeypatch.setattr(match_mod, "compress_cull", guarded_compress)
    monkeypatch.setattr(rh, "ensure_pgn_export_ready", guarded_ensure)
    yield
