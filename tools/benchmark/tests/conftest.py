"""L2′: redirect live harness dirs; T1/M1/M2: isolate PGN store from the real mount."""

from __future__ import annotations

import builtins
import io
import os
import pathlib
import sys
from typing import Any, Callable

import pytest

# Hard-coded production path strings — tests must never resolve or touch these.
# Compared as literal prefixes; the real mount is never stat'd or rglob'd.
_REAL_PGN_EXPORT = (
    "/cursor/stores/store-ea8ab544-e41a-45a9-b269-002a0b3632b2/nabla/pgn"
)
_REAL_STORE_MOUNT = "/cursor/stores/store-ea8ab544-e41a-45a9-b269-002a0b3632b2"

_SESSION_VIOLATIONS: list[str] = []
_AUDIT_HOOK_INSTALLED = False
_FS_WRAP_INSTALLED = False

# When set (meta-probes), the guard watches this fake prefix instead of the real
# store, so probes never need a real syscall against the production path.
_GUARD_PREFIX_OVERRIDE: str | None = None


def _guard_prefixes() -> tuple[str, str]:
    # Hazard: subprocess probes retarget via env so they never name the real store.
    env_override = os.environ.get("NABLA_TEST_GUARD_PREFIX")
    if env_override:
        p = os.path.normpath(env_override)
        return p, p
    if _GUARD_PREFIX_OVERRIDE:
        p = os.path.normpath(_GUARD_PREFIX_OVERRIDE)
        return p, p
    return _REAL_STORE_MOUNT, _REAL_PGN_EXPORT


def _is_guarded_store_path(path: object) -> bool:
    try:
        text = os.fspath(path) if not isinstance(path, str) else path
    except TypeError:
        return False
    text = os.path.normpath(os.path.expanduser(text))
    mount, pgn = _guard_prefixes()
    if text == pgn or text == mount:
        return True
    return text.startswith(mount + os.sep)


def _record_and_raise(via: str, path: object) -> None:
    msg = f"guard:{via}:{path}"
    _SESSION_VIOLATIONS.append(msg)
    raise RuntimeError(
        f"session store guard: FS touch of registered path via {via}: {path}"
    )


def _check_path(via: str, path: object) -> None:
    if path is not None and _is_guarded_store_path(path):
        _record_and_raise(via, path)


# --- Audit hook backstop (events that still fire) ---------------------------------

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
    if event not in _AUDIT_PATH_EVENTS or not args:
        return
    candidates: list[object] = list(args[:2]) if event == "os.rename" else [args[0]]
    for path in candidates:
        if path is None:
            continue
        try:
            if _is_guarded_store_path(path):
                _record_and_raise(f"audit:{event}", path)
        except (TypeError, ValueError):
            continue


def _wrap_os_fn(name: str, orig: Callable[..., Any]) -> Callable[..., Any]:
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        if name in {"symlink", "link"} and len(args) > 1:
            # Destination link path is what must not land under the store.
            _check_path(f"os.{name}", args[1])
        elif args:
            _check_path(f"os.{name}", args[0])
        if name == "rename" and len(args) > 1:
            _check_path(f"os.{name}", args[1])
        return orig(*args, **kwargs)

    wrapped.__name__ = getattr(orig, "__name__", name)
    wrapped.__wrapped__ = orig  # type: ignore[attr-defined]
    return wrapped


def _wrap_path_method(name: str, orig: Callable[..., Any]) -> Callable[..., Any]:
    def wrapped(self: pathlib.Path, *args: Any, **kwargs: Any) -> Any:
        _check_path(f"Path.{name}", self)
        return orig(self, *args, **kwargs)

    wrapped.__name__ = getattr(orig, "__name__", name)
    wrapped.__wrapped__ = orig  # type: ignore[attr-defined]
    return wrapped


def _install_fs_wrappers() -> None:
    """M1: wrap os.* and pathlib methods so guarded paths abort before the syscall."""
    global _FS_WRAP_INSTALLED
    if _FS_WRAP_INSTALLED:
        return
    for name in (
        "stat",
        "lstat",
        "access",
        "listdir",
        "scandir",
        "mkdir",
        "makedirs",
        "remove",
        "unlink",
        "rmdir",
        "rename",
        "symlink",
        "link",
        "chmod",
        "chown",
        "truncate",
        "utime",
    ):
        if hasattr(os, name):
            setattr(os, name, _wrap_os_fn(name, getattr(os, name)))

    _orig_open = builtins.open

    def _open_guarded(file, *args, **kwargs):  # noqa: ANN001
        _check_path("builtins.open", file)
        return _orig_open(file, *args, **kwargs)

    builtins.open = _open_guarded  # type: ignore[assignment]

    if hasattr(io, "open"):
        _orig_io_open = io.open

        def _io_open_guarded(file, *args, **kwargs):  # noqa: ANN001
            _check_path("io.open", file)
            return _orig_io_open(file, *args, **kwargs)

        io.open = _io_open_guarded  # type: ignore[assignment]

    for name in (
        "stat",
        "lstat",
        "exists",
        "is_dir",
        "is_file",
        "is_symlink",
        "resolve",
        "iterdir",
        "mkdir",
        "open",
        "symlink_to",
        "chmod",
    ):
        if hasattr(pathlib.Path, name):
            setattr(
                pathlib.Path,
                name,
                _wrap_path_method(name, getattr(pathlib.Path, name)),
            )
    _FS_WRAP_INSTALLED = True


def pytest_configure(config: pytest.Config) -> None:
    """Install store guards as early as possible (session start)."""
    global _AUDIT_HOOK_INSTALLED
    os.environ.setdefault("NABLA_HARNESS_TEST_MODE", "1")
    _install_fs_wrappers()
    if not _AUDIT_HOOK_INSTALLED:
        sys.addaudithook(_audit_store_guard)
        _AUDIT_HOOK_INSTALLED = True


@pytest.fixture(scope="session", autouse=True)
def _session_forbid_real_pgn_store():
    """Any real-store resolution/touch fails the whole session."""
    yield
    # Always record the touch count for the report (must be 0).
    count_path = pathlib.Path("/tmp/nabla_store_touch_count.txt")
    count_path.write_text(f"{len(_SESSION_VIOLATIONS)}\n", encoding="utf-8")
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
    """Every test uses a tmp store; real path resolution fails the session.

    Sets module-level ``_STORE_ROOT_OVERRIDE`` and ``DEFAULT_PGN_EXPORT_DIR`` via
    monkeypatch (never env vars). Sets ``NABLA_HARNESS_TEST_MODE=1`` so production
    code refuses the hard-coded registered prefix lexically.
    """
    import harness.match as match_mod
    import run_harness as rh

    mount = tmp_path / "pgn_store_mount"
    mount.mkdir()
    standin_pgn = mount / "nabla" / "pgn"
    monkeypatch.setattr(match_mod, "_STORE_ROOT_OVERRIDE", mount)
    monkeypatch.setattr(match_mod, "DEFAULT_PGN_EXPORT_DIR", standin_pgn)
    monkeypatch.setenv(match_mod.HARNESS_TEST_MODE_ENV, "1")
    monkeypatch.delenv(match_mod.PGN_EXPORT_DIR_ENV, raising=False)
    monkeypatch.setenv(match_mod.HARNESS_TEST_INJECT_ENV, "1")

    standin = str(os.path.normpath(os.path.abspath(str(mount))))

    def _forbid_real(path: pathlib.Path, via: str) -> None:
        text = str(pathlib.Path(path))
        if _is_guarded_store_path(text) and not text.startswith(standin):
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
