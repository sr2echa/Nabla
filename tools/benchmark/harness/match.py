"""Primary-track GSPRT match runner (A1-rev1: nodes-only confirmatory/sigma)."""

from __future__ import annotations

import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from typing import Any

from .book import assert_confirmatory_order, assert_h5_rounds, assert_no_wrap
import os

from .config import (
    ART_DIR,
    CONCURRENCY,
    FASTCHESS,
    HASH_MB,
    NABLA,
    PRIMARY_NODES,
    PRIMARY_TRACK,
    ROOT,
    RUN_DIR,
    THREADS,
    EngineConfig,
    engine_fastchess_args,
    fastchess_version,
    require_fastchess_183,
    sha256_file,
)
from .gsprt import GSPRT, GSPRTConfig, pentanomial_elo_ci
from .registration import H5_SPRT, confirmatory_alpha, require_h5_ready
from .structural import MoveRecord, check_structural

# fastchess engine log: "<---" = to engine, "--->" = from engine.
ENGINE_TELEMETRY_RE = re.compile(
    r"\s(\S+)\s+--->\s+info string nabla_telemetry level=(\d+) param_hash=([0-9a-f]+) "
    r"evaluations=(\d+) nodes=(\d+) seldepth=(\d+) budget_exhausted=([01])"
)
ENGINE_POSITION_RE = re.compile(
    r"\s(\S+)\s+<---\s+position (?:fen (.+)|startpos)(?: moves (.*))?$"
)
ENGINE_GO_RE = re.compile(r"\s(\S+)\s+<---\s+go\b")
ENGINE_BEST_RE = re.compile(r"\s(\S+)\s+--->\s+bestmove (\S+)")
_TIME_FORFEIT_RE = re.compile(
    r"(?i)forfeits on time|loses on time|time forfeit|lost on time"
)
_INFO_STRING_ERROR_RE = re.compile(r"(?i)\binfo string error\b")

# V33-32: PGN .zst export (phase-3+). 5 MiB is a git-commit policy only —
# never used to decide what to keep or export.
DEFAULT_PGN_EXPORT_DIR = pathlib.Path(
    "/cursor/stores/store-ea8ab544-e41a-45a9-b269-002a0b3632b2/nabla/pgn"
)
# Hard-coded registered prefix (never monkeypatched). Lexical test-mode guard.
REGISTERED_STORE_PREFIX = (
    "/cursor/stores/store-ea8ab544-e41a-45a9-b269-002a0b3632b2"
)
PGN_EXPORT_DIR_ENV = "NABLA_PGN_EXPORT_DIR"
BENCH_PHASE_ENV = "NABLA_BENCH_PHASE"
# Inject gate for run_match(inject=…) only — never a store-path override.
HARNESS_TEST_INJECT_ENV = "NABLA_HARNESS_TEST_INJECT"
# Set by conftest only. When "1", any path under REGISTERED_STORE_PREFIX is
# refused lexically (no stat/lstat/resolve) before production FS work.
HARNESS_TEST_MODE_ENV = "NABLA_HARNESS_TEST_MODE"
# Test-only mount stand-in. NEVER read from the environment. Conftest sets this
# via monkeypatch.setattr(match, "_STORE_ROOT_OVERRIDE", mount). Production
# always leaves it None so registered exports use DEFAULT_PGN_EXPORT_DIR only.
_STORE_ROOT_OVERRIDE: pathlib.Path | None = None
GIT_TRACKED_ARTIFACT_MAX_BYTES = 5 * 1024 * 1024
EVIDENCE_BRANCH = "bench/evidence"
EVIDENCE_STATUS_PENDING = "PENDING"
EVIDENCE_STATUS_FINALIZED = "FINALIZED"
EVIDENCE_STATUS_FAILED = "FAILED"


def registered_pgn_store_root() -> pathlib.Path:
    """Effective PGN store root (``…/nabla/pgn``).

    When ``_STORE_ROOT_OVERRIDE`` is set (tests only), returns
    ``<override>/nabla/pgn``. Otherwise the registered constant
    ``DEFAULT_PGN_EXPORT_DIR``. Registered export paths must still use
    ``DEFAULT_PGN_EXPORT_DIR`` directly — see ``ensure_pgn_export_ready``.
    """
    if _STORE_ROOT_OVERRIDE is not None:
        root = pathlib.Path(_STORE_ROOT_OVERRIDE) / "nabla" / "pgn"
        refuse_real_store_path_in_test(root, via="registered_pgn_store_root")
        return root
    refuse_real_store_path_in_test(
        DEFAULT_PGN_EXPORT_DIR, via="registered_pgn_store_root"
    )
    return DEFAULT_PGN_EXPORT_DIR


def registered_store_mount() -> pathlib.Path:
    """Store mount (``…/store-ea8ab544-…``); ``nabla/pgn`` may be created under it."""
    if _STORE_ROOT_OVERRIDE is not None:
        mount = pathlib.Path(_STORE_ROOT_OVERRIDE)
        refuse_real_store_path_in_test(mount, via="registered_store_mount")
        return mount
    mount = DEFAULT_PGN_EXPORT_DIR.parent.parent
    refuse_real_store_path_in_test(mount, via="registered_store_mount")
    return mount


def resolve_pgn_export_dir(
    override: pathlib.Path | None = None,
) -> pathlib.Path | None:
    """Explicit export dir from arg or ``NABLA_PGN_EXPORT_DIR``.

    Does **not** fall back to the registered store (F5): unregistered phase-3
    runs need an explicit dir; registered runs use ``DEFAULT_PGN_EXPORT_DIR``.
    """
    if override is not None:
        refuse_real_store_path_in_test(override, via="resolve_pgn_export_dir")
        return pathlib.Path(override)
    env = os.environ.get(PGN_EXPORT_DIR_ENV)
    if env:
        refuse_real_store_path_in_test(env, via="resolve_pgn_export_dir.env")
        return pathlib.Path(env)
    return None


def resolve_bench_phase(override: int | None = None) -> int | None:
    if override is not None:
        return int(override)
    raw = os.environ.get(BENCH_PHASE_ENV)
    if raw is None or str(raw).strip() == "":
        return None
    return int(raw)


def _path_has_dotdot(path: pathlib.Path | str) -> bool:
    """True when any path component is ``..`` (before normalisation)."""
    return ".." in pathlib.PurePath(os.fspath(path)).parts


def _norm_path(path: pathlib.Path) -> pathlib.Path:
    """Expanduser + abspath + normpath only (lexical — no resolve/stat).

    Rejects ``..`` components (L-a). Symlink safety is handled separately via
    ``lstat`` / ``is_symlink`` checks.
    """
    if _path_has_dotdot(path):
        raise RuntimeError(f"export path must not contain '..' components: {path}")
    expanded = os.path.expanduser(os.fspath(path))
    return pathlib.Path(os.path.normpath(os.path.abspath(expanded)))


def _path_is_under(path: pathlib.Path, root: pathlib.Path) -> bool:
    """True when ``path`` is ``root`` or a subpath after lexical normalisation.

    Rejects paths with a ``..`` component (L-a). No ``resolve()`` / FS touch.
    """
    if _path_has_dotdot(path) or _path_has_dotdot(root):
        return False
    path_n = _norm_path(path)
    root_n = _norm_path(root)
    if path_n == root_n:
        return True
    try:
        path_n.relative_to(root_n)
        return True
    except ValueError:
        return False


def lexical_under_registered_store(path: pathlib.Path | str) -> bool:
    """True when ``path`` is under the hard-coded registered prefix (no FS I/O)."""
    if _path_has_dotdot(path):
        return False
    text = os.path.normpath(os.path.abspath(os.path.expanduser(os.fspath(path))))
    prefix = os.path.normpath(REGISTERED_STORE_PREFIX)
    return text == prefix or text.startswith(prefix + os.sep)


def refuse_real_store_path_in_test(path: pathlib.Path | str, *, via: str) -> None:
    """PL §3: in test mode, raise if ``path`` is under the real store (lexical)."""
    if os.environ.get(HARNESS_TEST_MODE_ENV) != "1":
        return
    if lexical_under_registered_store(path):
        raise RuntimeError(
            f"test mode refuses real registered store path via {via}: {path}"
        )


def pgn_export_dir_under_store(path: pathlib.Path) -> bool:
    """True when ``path`` is under the *registered constant* (not the override)."""
    return _path_is_under(path, DEFAULT_PGN_EXPORT_DIR)


def probe_export_dir_writable(dest: pathlib.Path) -> None:
    """Write/fsync/read-back/delete probe — production preflight only."""
    refuse_real_store_path_in_test(dest, via="probe_export_dir_writable")
    probe = dest / f".nabla_write_probe_{os.getpid()}"
    payload = b"nabla-write-probe\n"
    try:
        with probe.open("wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        got = probe.read_bytes()
        if got != payload:
            raise RuntimeError(
                f"pgn export dir write probe mismatch: {dest} "
                f"(wrote {len(payload)} read {len(got)})"
            )
    finally:
        probe.unlink(missing_ok=True)


def make_pgn_export_run_id(tag: str, short_sha: str) -> str:
    """Unique export id: tag + UTC timestamp + short sha (no overwrite collisions)."""
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    sha = re.sub(r"[^0-9a-fA-F]", "", short_sha)[:8] or "00000000"
    safe_tag = re.sub(r"[^\w.-]+", "_", tag)
    return f"{safe_tag}_{ts}_{sha}"


def refuse_symlink_mount_ancestors(mount: pathlib.Path) -> None:
    """L-c: refuse if the mount or any ancestor is a symlink (lstat / is_symlink)."""
    cur = pathlib.Path(os.path.expanduser(os.fspath(mount)))
    # Walk with absolute() (no resolve) so we do not follow symlinks.
    cur = cur if cur.is_absolute() else (pathlib.Path.cwd() / cur)
    seen: set[str] = set()
    while True:
        key = os.fspath(cur)
        if key in seen:
            break
        seen.add(key)
        if cur.is_symlink():
            raise RuntimeError(
                f"refuse symlinked store mount or ancestor: {cur}"
            )
        parent = cur.parent
        if parent == cur:
            break
        cur = parent


def refuse_symlink_export_components(
    mount: pathlib.Path, dest: pathlib.Path
) -> None:
    """F3: refuse if any path component from ``mount`` down to ``dest`` is a symlink.

    Uses ``Path.is_symlink()`` / ``lstat`` — never ``resolve()`` for the check.
    """
    mount = pathlib.Path(mount)
    dest = pathlib.Path(dest)
    if _path_has_dotdot(dest) or _path_has_dotdot(mount):
        raise RuntimeError(
            f"export path must not contain '..' components: mount={mount} dest={dest}"
        )
    mount_abs = pathlib.Path(os.path.normpath(os.path.expanduser(os.fspath(mount))))
    dest_abs = pathlib.Path(os.path.normpath(os.path.expanduser(os.fspath(dest))))
    if not mount_abs.is_absolute():
        mount_abs = pathlib.Path.cwd() / mount_abs
    if not dest_abs.is_absolute():
        dest_abs = pathlib.Path.cwd() / dest_abs
    try:
        rel = dest_abs.relative_to(mount_abs)
    except ValueError as exc:
        raise RuntimeError(
            f"export dir {dest} is not under store mount {mount}"
        ) from exc
    cur = mount_abs
    for part in rel.parts:
        cur = cur / part
        if cur.is_symlink():
            raise RuntimeError(
                f"refuse symlink in pgn export path component: {cur}"
            )


def ensure_pgn_export_ready(
    *,
    registered: bool,
    export_dir: pathlib.Path | None = None,
) -> pathlib.Path:
    """Pre-flight export dir for phase-3+ runs.

    Registered (H5/σ): always the ``DEFAULT_PGN_EXPORT_DIR`` constant — the
    test ``_STORE_ROOT_OVERRIDE``, ``NABLA_PGN_EXPORT_DIR``, and any other root
    are refused. Missing store *mount* is a hard failure; missing ``nabla/pgn``
    under an OK mount is created with ``mkdir -p``. Symlinked mount/ancestors
    (L-c) and symlinked components from the mount down to the export dir (F3)
    are refused. Paths with ``..`` are refused (L-a).

    Unregistered: requires an explicit existing ``export_dir`` (arg); no
    ``mkdir -p`` (F5/F6). Does not default to the registered store. An
    explicit dir under the registered store root is refused (L-d).
    """
    if registered:
        # Always the registered constant — ignore override / env / foreign dirs.
        store = DEFAULT_PGN_EXPORT_DIR
        mount = store.parent.parent
        dest = pathlib.Path(export_dir) if export_dir is not None else store
        refuse_real_store_path_in_test(mount, via="ensure_pgn_export_ready.mount")
        refuse_real_store_path_in_test(dest, via="ensure_pgn_export_ready.dest")
        if _path_has_dotdot(dest):
            raise RuntimeError(
                f"registered export dir must not contain '..' components: {dest}"
            )
        if not _path_is_under(dest, store):
            raise RuntimeError(
                "registered run (H5/σ) pgn export dir must resolve under "
                f"{store}; got {dest} "
                "(non-registered runs cannot count for H5 or σ)"
            )
        if (not mount.is_dir()) or (not os.access(mount, os.W_OK)):
            raise RuntimeError(
                f"registered store mount missing or not writable: {mount}"
            )
        refuse_symlink_mount_ancestors(mount)
        refuse_symlink_export_components(mount, dest)
        # Missing pgn/ under an OK mount is not a failure — create it.
        dest.mkdir(parents=True, exist_ok=True)
        if not os.access(dest, os.W_OK):
            raise RuntimeError(f"pgn export dir not writable after mkdir: {dest}")
        probe_export_dir_writable(dest)
        return _norm_path(dest)

    # Unregistered: explicit dir required; must already exist (F5/F6).
    dest = pathlib.Path(export_dir) if export_dir is not None else None
    if dest is None:
        dest = resolve_pgn_export_dir(None)
    if dest is None:
        raise RuntimeError(
            "unregistered phase-3+ export requires an explicit export dir "
            f"(set {PGN_EXPORT_DIR_ENV} or pass export_dir); "
            "refusing implicit registered store"
        )
    refuse_real_store_path_in_test(dest, via="ensure_pgn_export_ready.unregistered")
    if _path_has_dotdot(dest):
        raise RuntimeError(
            f"unregistered export dir must not contain '..' components: {dest}"
        )
    # L-d: refuse explicit dirs under the registered store root/mount.
    store_mount = DEFAULT_PGN_EXPORT_DIR.parent.parent
    if _path_is_under(dest, store_mount) or _path_is_under(dest, DEFAULT_PGN_EXPORT_DIR):
        raise RuntimeError(
            "unregistered export dir refused under registered store root: "
            f"{dest}"
        )
    if not dest.is_dir():
        raise RuntimeError(
            f"unregistered export dir must already exist (no mkdir -p): {dest}"
        )
    if not os.access(dest, os.W_OK):
        raise RuntimeError(f"pgn export dir not writable: {dest}")
    return _norm_path(dest)


def force_bench_phase_export(phase: int = 3) -> None:
    """Force phase-3+ so PGN export is mandatory (H5 / σ)."""
    os.environ[BENCH_PHASE_ENV] = str(int(phase))


def ensure_dirs() -> None:
    ART_DIR.mkdir(parents=True, exist_ok=True)


def count_book_positions(book: pathlib.Path) -> int:
    text = book.read_text(encoding="utf-8", errors="replace")
    if book.suffix.lower() == ".epd" or book.name.endswith(".epd") or ".epd." in book.name:
        return sum(
            1 for line in text.splitlines() if line.strip() and not line.startswith("#")
        )
    return len(re.findall(r'\[Event "', text))


def compress_cull(
    path: pathlib.Path,
    kind: str,
    *,
    run_id: str | None = None,
    phase: int | None = None,
    export_dir: pathlib.Path | None = None,
    require_registered_store: bool = False,
    allow_export: bool = True,
    export_skip_reason: str | None = None,
) -> dict[str, Any]:
    """Compress ``path`` to ``.zst``; never delete the archive (V33-32).

    Raw may be deleted only after a successful verify (decompress + byte length
    and sha256 match). PGN archives for phase-3+ runs are exported only when
    ``zst_verified`` is True and ``allow_export`` is True (inject/empty/zero-game
    registered runs must pass ``allow_export=False``). Existing or dangling
    symlink destinations are refused. The exported copy is re-hashed. The 5 MiB
    limit applies only to files committed to git
    (``GIT_TRACKED_ARTIFACT_MAX_BYTES``), never to keep/export.
    """
    import zstandard as zstd

    if not path.exists():
        return {}
    raw = path.read_bytes()
    out = path.with_suffix(path.suffix + ".zst")
    compressed = zstd.ZstdCompressor(level=10).compress(raw)
    out.write_bytes(compressed)
    zst_bytes = out.stat().st_size
    zst_sha256 = hashlib.sha256(compressed).hexdigest()
    meta: dict[str, Any] = {
        kind: str(path),
        f"{kind}_zst": str(out),
        "raw_bytes": len(raw),
        "zst_bytes": zst_bytes,
        "zst_sha256": zst_sha256,
        "raw_mb": round(len(raw) / (1024 * 1024), 3),
        "zst_mb": round(zst_bytes / (1024 * 1024), 3),
        "raw_deleted": False,
        "zst_verified": False,
    }

    verified = False
    try:
        decompressed = zstd.ZstdDecompressor().decompress(out.read_bytes())
        raw_sha = hashlib.sha256(raw).hexdigest()
        dec_sha = hashlib.sha256(decompressed).hexdigest()
        verified = len(decompressed) == len(raw) and dec_sha == raw_sha
    except Exception:  # noqa: BLE001 — corrupt/truncated zst keeps the raw
        verified = False
    meta["zst_verified"] = verified
    if verified:
        path.unlink(missing_ok=True)
        meta["raw_deleted"] = True

    # Phase-3+: export verified PGN zst only (L5: never export a failed verify).
    # F5: registered=True or an explicit export_dir required — no implicit store.
    eff_phase = resolve_bench_phase(phase)
    if kind == "pgn" and eff_phase is not None and eff_phase >= 3:
        if not verified:
            meta["pgn_export_skipped"] = "zst_verify_failed"
        elif not allow_export:
            meta["pgn_export_skipped"] = (
                export_skip_reason or "export_refused_nonreal_run"
            )
        elif not require_registered_store and export_dir is None:
            meta["pgn_export_skipped"] = "export_dir_not_configured"
        else:
            dest_dir = ensure_pgn_export_ready(
                registered=bool(require_registered_store),
                export_dir=export_dir,
            )
            rid = run_id if run_id is not None else path.stem
            dest = dest_dir / f"{rid}.pgn.zst"
            refuse_real_store_path_in_test(dest, via="compress_cull.export")
            # Refuse existing files and dangling/existing symlinks (N1).
            if dest.exists() or dest.is_symlink():
                raise RuntimeError(f"refuse pgn export overwrite or symlink: {dest}")
            shutil.copy2(out, dest)
            export_sha = hashlib.sha256(dest.read_bytes()).hexdigest()
            if export_sha != zst_sha256:
                dest.unlink(missing_ok=True)
                raise RuntimeError(
                    f"pgn export sha256 mismatch: source={zst_sha256} "
                    f"exported={export_sha} path={dest}"
                )
            meta["pgn_export"] = str(dest)
            meta["pgn_export_sha256"] = export_sha
            meta["pgn_export_bytes"] = dest.stat().st_size
            meta["pgn_export_run_id"] = rid
            # Dual-write phase (a): stage a copy for the bench/evidence orphan
            # branch (cloud agent commits; harness never pushes).
            if require_registered_store:
                staging = evidence_staging_path(rid)
                staging.parent.mkdir(parents=True, exist_ok=True)
                if staging.exists() or staging.is_symlink():
                    raise RuntimeError(
                        f"refuse evidence staging overwrite or symlink: {staging}"
                    )
                shutil.copy2(out, staging)
                stage_sha = hashlib.sha256(staging.read_bytes()).hexdigest()
                if stage_sha != export_sha:
                    staging.unlink(missing_ok=True)
                    dest.unlink(missing_ok=True)
                    raise RuntimeError(
                        f"evidence staging sha256 mismatch: store={export_sha} "
                        f"staging={stage_sha}"
                    )
                meta["evidence_status"] = EVIDENCE_STATUS_PENDING
                meta["evidence_branch"] = EVIDENCE_BRANCH
                meta["evidence_staging_path"] = str(staging)
                meta["evidence_store_sha256"] = export_sha
                meta["evidence_relpath"] = f"evidence/{rid}/{rid}.pgn.zst"
    return meta


def evidence_staging_path(run_id: str) -> pathlib.Path:
    """Local staging path the cloud agent commits to ``bench/evidence``."""
    safe = re.sub(r"[^\w.-]+", "_", run_id)
    return ART_DIR / "evidence_staging" / safe / f"{safe}.pgn.zst"


def evidence_relpath(run_id: str) -> str:
    """Canonical blob path on ``bench/evidence``."""
    return f"evidence/{run_id}/{run_id}.pgn.zst"


_RUN_ID_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


def validate_evidence_run_id(run_id: str) -> str:
    """Refuse empty / ``.`` / ``..`` / path-escape run ids."""
    rid = str(run_id or "").strip()
    if not rid or rid in {".", ".."} or not _RUN_ID_RE.fullmatch(rid):
        raise RuntimeError(f"invalid evidence run_id: {run_id!r}")
    if "/" in rid or "\\" in rid:
        raise RuntimeError(f"invalid evidence run_id path escape: {run_id!r}")
    return rid


def _git(
    *args: str,
    cwd: pathlib.Path | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd) if cwd is not None else None,
        capture_output=True,
        text=True,
        check=check,
    )


def verify_evidence_commit_on_branch(
    *,
    repo: pathlib.Path,
    commit_sha: str,
    remote: str = "origin",
) -> str:
    """Confirm ``commit_sha`` is a real commit reachable from ``bench/evidence``.

    Checks local tip ancestry and the remote tip (``ls-remote`` + fetch +
    ``merge-base --is-ancestor``). Rejects fake or unpushed shas.
    """
    repo = pathlib.Path(repo)
    commit = str(commit_sha or "").strip()
    if not commit:
        raise RuntimeError("evidence_finalize_missing_branch_commit")
    try:
        resolved = _git(
            "rev-parse", "--verify", f"{commit}^{{commit}}", cwd=repo
        ).stdout.strip()
    except subprocess.CalledProcessError as exc:
        raise RuntimeError("evidence_finalize_commit_not_found") from exc
    local_ok = (
        _git(
            "merge-base",
            "--is-ancestor",
            resolved,
            f"refs/heads/{EVIDENCE_BRANCH}",
            cwd=repo,
            check=False,
        ).returncode
        == 0
    )
    if not local_ok:
        raise RuntimeError("evidence_finalize_commit_not_on_local_branch")
    ls = _git(
        "ls-remote",
        remote,
        f"refs/heads/{EVIDENCE_BRANCH}",
        cwd=repo,
        check=False,
    )
    if ls.returncode != 0 or not str(ls.stdout or "").strip():
        raise RuntimeError("evidence_finalize_remote_branch_missing")
    remote_sha = str(ls.stdout).split()[0].strip()
    fetch = _git(
        "fetch",
        "--no-tags",
        remote,
        f"refs/heads/{EVIDENCE_BRANCH}",
        cwd=repo,
        check=False,
    )
    if fetch.returncode != 0:
        raise RuntimeError("evidence_finalize_remote_fetch_failed")
    remote_ok = (
        _git(
            "merge-base",
            "--is-ancestor",
            resolved,
            remote_sha,
            cwd=repo,
            check=False,
        ).returncode
        == 0
    )
    if not remote_ok:
        raise RuntimeError("evidence_finalize_commit_not_on_remote_branch")
    return resolved


def hash_blob_at_commit(
    *,
    repo: pathlib.Path,
    commit_sha: str,
    relpath: str,
) -> str:
    """sha256 of the blob at ``relpath`` in ``commit_sha`` (git cat-file)."""
    try:
        blob = _git(
            "rev-parse",
            f"{commit_sha}:{relpath}",
            cwd=repo,
        ).stdout.strip()
    except subprocess.CalledProcessError as exc:
        raise RuntimeError("evidence_finalize_blob_path_missing") from exc
    raw = subprocess.run(
        ["git", "cat-file", "-p", blob],
        cwd=str(repo),
        capture_output=True,
        check=True,
    ).stdout
    return hashlib.sha256(raw).hexdigest()


def recompute_usable_after_evidence(result: dict[str, Any]) -> dict[str, Any]:
    """Clear evidence-pending markers and recompute ``usable`` from all checks."""
    out = dict(result)
    structural = dict(out.get("structural") or {})
    failures = [
        f
        for f in (structural.get("failures") or [])
        if f != "evidence_pending_finalize"
    ]
    structural["failures"] = failures
    structural["passed"] = len(failures) == 0
    out["structural"] = structural

    reason = out.get("invalid_reason")
    if isinstance(reason, str) and (
        reason.startswith("evidence_") or reason == "evidence_pending_finalize"
    ):
        out.pop("invalid_reason", None)

    gsprt = dict(out.get("gsprt") or {})
    if gsprt.get("stopped_reason") == "evidence_pending_finalize":
        gsprt.pop("stopped_reason", None)
        if gsprt.get("decision") == "invalid_run" and structural["passed"]:
            gsprt["decision"] = "evidence_finalized"
        out["gsprt"] = gsprt

    post = out.get("post")
    post_ok = True if not isinstance(post, dict) else bool(post.get("ok", True))
    pgn = out.get("pgn") if isinstance(out.get("pgn"), dict) else {}
    evidence_ok = pgn.get("evidence_status") == EVIDENCE_STATUS_FINALIZED
    export_ok = True
    if out.get("registered") is True and not pgn.get("pgn_export"):
        export_ok = False
        if "pgn_export_missing" not in failures:
            failures = list(failures) + ["pgn_export_missing"]
            structural["failures"] = failures
            structural["passed"] = False
            out["structural"] = structural

    usable = bool(structural["passed"]) and post_ok and evidence_ok and export_ok
    leftover = out.get("invalid_reason")
    if isinstance(leftover, str) and leftover.strip():
        usable = False
    out["usable"] = usable
    out["invalid"] = not usable
    if not usable and not out.get("invalid_reason"):
        if not evidence_ok:
            out["invalid_reason"] = "evidence_not_finalized"
        elif not structural["passed"]:
            out["invalid_reason"] = "structural_failures_remain"
        elif not post_ok:
            out["invalid_reason"] = "post_failed"
        else:
            out["invalid_reason"] = "finalize_not_usable"
    if usable:
        out.pop("invalid_reason", None)
    return out


def atomic_write_text(path: pathlib.Path, body: str) -> None:
    """Write ``path``, fsync, and close (no rename dance required by F1)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        fh.write(body)
        fh.flush()
        os.fsync(fh.fileno())


def promote_invalid_to_usable_json(result_path: pathlib.Path, body: str) -> pathlib.Path:
    """F1: write ``<stem>.json``, fsync, then unlink ``<stem>.INVALID.json``."""
    result_path = pathlib.Path(result_path)
    name = result_path.name
    if name.endswith(".INVALID.json"):
        stem = name[: -len(".INVALID.json")]
        usable_path = result_path.with_name(f"{stem}.json")
        invalid_path = result_path
    elif name.endswith(".json"):
        stem = name[: -len(".json")]
        usable_path = result_path
        invalid_path = result_path.with_name(f"{stem}.INVALID.json")
    else:
        raise RuntimeError(f"finalize-evidence: unexpected result name: {name}")
    atomic_write_text(usable_path, body)
    if invalid_path.is_file() and invalid_path != usable_path:
        invalid_path.unlink()
    return usable_path


def finalize_evidence(
    result: dict[str, Any],
    *,
    repo: pathlib.Path,
    run_id: str,
    branch_commit_sha: str,
    remote: str = "origin",
) -> dict[str, Any]:
    """Phase (b): verify git blob + store copy; recompute usable (F1/F2).

    Does **not** trust a caller-supplied blob sha string — hashes are read from
    the store file and from ``git cat-file`` at the verified commit.
    """
    rid = validate_evidence_run_id(run_id)
    relpath = evidence_relpath(rid)
    out = dict(result)
    out_pgn = dict(out.get("pgn") if isinstance(out.get("pgn"), dict) else {})
    recorded = str(
        out_pgn.get("evidence_store_sha256") or out_pgn.get("pgn_export_sha256") or ""
    ).strip().lower()
    store_path = out_pgn.get("pgn_export")
    if not recorded:
        out_pgn["evidence_status"] = EVIDENCE_STATUS_FAILED
        out_pgn["evidence_error"] = "missing_store_sha256"
        out["usable"] = False
        out["invalid"] = True
        out["invalid_reason"] = "evidence_finalize_missing_store_sha"
        out["pgn"] = out_pgn
        return out
    if not store_path:
        out_pgn["evidence_status"] = EVIDENCE_STATUS_FAILED
        out_pgn["evidence_error"] = "missing_pgn_export_path"
        out["usable"] = False
        out["invalid"] = True
        out["invalid_reason"] = "evidence_finalize_missing_store_path"
        out["pgn"] = out_pgn
        return out
    refuse_real_store_path_in_test(store_path, via="finalize_evidence.store")
    store_file = pathlib.Path(store_path)
    if not store_file.is_file():
        out_pgn["evidence_status"] = EVIDENCE_STATUS_FAILED
        out_pgn["evidence_error"] = "store_file_missing"
        out["usable"] = False
        out["invalid"] = True
        out["invalid_reason"] = "evidence_finalize_store_missing"
        out["pgn"] = out_pgn
        return out

    try:
        commit = verify_evidence_commit_on_branch(
            repo=pathlib.Path(repo),
            commit_sha=branch_commit_sha,
            remote=remote,
        )
        blob_sha = hash_blob_at_commit(
            repo=pathlib.Path(repo), commit_sha=commit, relpath=relpath
        )
    except RuntimeError as exc:
        code = str(exc)
        out_pgn["evidence_status"] = EVIDENCE_STATUS_FAILED
        out_pgn["evidence_error"] = code
        out["usable"] = False
        out["invalid"] = True
        out["invalid_reason"] = code
        out["pgn"] = out_pgn
        return out

    store_sha = hashlib.sha256(store_file.read_bytes()).hexdigest()
    if not (store_sha == blob_sha == recorded):
        out_pgn["evidence_status"] = EVIDENCE_STATUS_FAILED
        out_pgn["evidence_error"] = "store_branch_sha_mismatch"
        out_pgn["evidence_branch_sha256"] = blob_sha
        out_pgn["evidence_store_sha256"] = store_sha
        out_pgn["evidence_recorded_sha256"] = recorded
        out["usable"] = False
        out["invalid"] = True
        out["invalid_reason"] = "evidence_finalize_sha_mismatch"
        out["pgn"] = out_pgn
        return out

    out_pgn["evidence_status"] = EVIDENCE_STATUS_FINALIZED
    out_pgn["evidence_branch_sha256"] = blob_sha
    out_pgn["evidence_store_sha256"] = store_sha
    out_pgn["evidence_branch_commit_sha"] = commit
    out_pgn["evidence_branch"] = EVIDENCE_BRANCH
    out_pgn["evidence_relpath"] = relpath
    out_pgn.pop("evidence_error", None)
    out["pgn"] = out_pgn
    return recompute_usable_after_evidence(out)


# Evaluator S1: fastchess prints LLR to 2 decimals; ITP approx error ~6e-4.
# Disagreement tolerance = half a unit in the last printed place + ITP error.
SPRT_FC_LLR_PRINT_DECIMALS = 2
SPRT_FC_LLR_HALF_ULP = 0.5 * (10 ** (-SPRT_FC_LLR_PRINT_DECIMALS))  # 0.005
SPRT_ITP_ERROR = 6e-4
SPRT_LLR_DISAGREE_TOL = SPRT_FC_LLR_HALF_ULP + SPRT_ITP_ERROR  # 5.6e-3

# V33-34: distinct stopped_reason strings for ΔLLR vs stop-vs-exact (check b).
SPRT_DELTA_LLR_ERROR = "sprt_delta_llr_error"
SPRT_STOP_VS_EXACT_ERROR = "sprt_stop_vs_exact_error"

# Accept labels used only when a matching fastchess stop line is present AND
# the exact harness LLR is not more than SPRT_LLR_DISAGREE_TOL (0.0056) inside
# the bound (see _stop_vs_exact_invalid / resolve_sprt_verdict stop path).
# Never accept on the approx (ITP) LLR alone — that stays sprt_continue_before_cap_error.
SPRT_ACCEPT_H1 = "sprt_accept_h1"
SPRT_ACCEPT_H0 = "sprt_accept_h0"
# Back-compat aliases (same strings).
SPRT_APPROX_ACCEPT_H1 = SPRT_ACCEPT_H1
SPRT_APPROX_ACCEPT_H0 = SPRT_ACCEPT_H0
SPRT_APPROX_CONTINUE = "sprt_continue"


def approx_llr_stopped_reason(
    llr: float, lower_bound: float, upper_bound: float
) -> str:
    """Map an LLR vs bounds to the accept/continue *label names* (labelling only).

    Does **not** decide a verdict by itself. ``resolve_sprt_verdict`` applies
    ``sprt_accept_h0``/``sprt_accept_h1`` only when a matching fastchess stop
    line is present and the exact harness LLR is not more than
    ``SPRT_LLR_DISAGREE_TOL`` (0.0056) inside the bound. A bare past-bound
    approx LLR with no stop remains ``sprt_continue_before_cap_error``.
    Does not change bounds, the LLR formula, or thresholds.
    """
    if float(llr) >= float(upper_bound):
        return SPRT_ACCEPT_H1
    if float(llr) <= float(lower_bound):
        return SPRT_ACCEPT_H0
    return SPRT_APPROX_CONTINUE

# Exact fastchess d7b47e8 stop line: fmt::format(
#   "SPRT ({}) completed - {} was accepted", getElo(), H0|H1)
_FC_SPRT_STOP_RE = re.compile(
    r"^SPRT\s*\([^)]*\)\s*completed\s*-\s*(H0|H1)\s+was\s+accepted\s*$"
)
_FC_LLR_LINE_RE = re.compile(
    r"^LLR:\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+|nan|inf))\b",
    re.IGNORECASE,
)


def parse_fastchess_summary(stdout: str) -> dict[str, Any]:
    g_m = re.findall(
        r"Games:\s*(\d+),\s*Wins:\s*(\d+),\s*Losses:\s*(\d+),\s*Draws:\s*(\d+)",
        stdout,
    )
    p_m = re.findall(
        r"Ptnml\(0-2\):\s*\[(\d+),\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+)\]",
        stdout,
    )
    if not g_m or not p_m:
        raise RuntimeError(f"Could not parse fastchess summary:\n{stdout[-1200:]}")
    games, wins, losses, draws = (int(x) for x in g_m[-1])
    return {
        "games": games,
        "wins": wins,
        "losses": losses,
        "draws": draws,
        "ptnml": [int(x) for x in p_m[-1]],
    }


def _is_fastchess_own_line(line: str) -> bool:
    """True for fastchess match output; false for engine UCI / info strings."""
    if "<---" in line or "--->" in line:
        return False
    if re.search(r"(?i)\binfo string\b", line):
        return False
    return True


def parse_fastchess_sprt(stdout: str) -> dict[str, Any]:
    """Parse fastchess SPRT stop + last printed LLR (fastchess lines only; 3g)."""
    fc_llr: float | None = None
    verdicts: list[str] = []
    for raw in stdout.splitlines():
        if not _is_fastchess_own_line(raw):
            continue
        line = raw.strip()
        stop = _FC_SPRT_STOP_RE.match(line)
        if stop:
            verdicts.append("accept_h0" if stop.group(1) == "H0" else "accept_h1")
            continue
        llr_m = _FC_LLR_LINE_RE.match(line)
        if llr_m:
            token = llr_m.group(1).lower()
            try:
                fc_llr = float(token)
            except ValueError:
                fc_llr = float("nan")
    unique = sorted(set(verdicts))
    conflict = len(unique) > 1
    verdict = None if conflict or not unique else unique[0]
    return {
        "fastchess_llr": fc_llr,
        "fastchess_verdict": verdict,
        "fastchess_sprt_stopped": verdict is not None,
        "fastchess_stop_conflict": conflict,
        "fastchess_stop_verdicts_seen": list(verdicts),
    }


def _llr_is_nonfinite(value: float | None) -> bool:
    """True if value is NaN or ±inf (None means 'absent', not non-finite)."""
    if value is None:
        return False
    v = float(value)
    return v != v or v == float("inf") or v == float("-inf")


def _stop_vs_exact_invalid(
    *,
    fastchess_verdict: str,
    harness_llr: float,
    lower_bound: float,
    upper_bound: float,
    disagree: float | None,
    flag: bool,
) -> str | None:
    """Return INVALID reason if stop disagrees with exact LLR; else None."""
    if flag:
        return (
            f"fastchess LLR and exact harness LLR disagree by {disagree} "
            f"> tol {SPRT_LLR_DISAGREE_TOL}"
        )
    if fastchess_verdict == "accept_h1" and float(harness_llr) < (
        float(upper_bound) - SPRT_LLR_DISAGREE_TOL
    ):
        return (
            f"fastchess H1 but exact LLR {harness_llr} is below "
            f"upper_bound−tol ({upper_bound - SPRT_LLR_DISAGREE_TOL})"
        )
    if fastchess_verdict == "accept_h0" and float(harness_llr) > (
        float(lower_bound) + SPRT_LLR_DISAGREE_TOL
    ):
        return (
            f"fastchess H0 but exact LLR {harness_llr} is above "
            f"lower_bound+tol ({lower_bound + SPRT_LLR_DISAGREE_TOL})"
        )
    return None


def resolve_sprt_verdict(
    *,
    fastchess_verdict: str | None,
    fastchess_llr: float | None,
    harness_llr: float,
    games: int,
    max_games: int,
    lower_bound: float,
    upper_bound: float,
    confirmatory: bool = False,
    stop_conflict: bool = False,
) -> dict[str, Any]:
    """Map fastchess stop + exact harness LLR to a match verdict (S1 / 3d–3g).

    Checks that always run *before* the cap branch (every path → INVALID):
    - Conflicting H0/H1 stop lines (3g) → ``sprt_stop_conflict_error``.
    - NaN/±inf from either fastchess or the exact recompute
      → ``sprt_llr_nonfinite_error``.
    - ΔLLR beyond ``SPRT_LLR_DISAGREE_TOL`` → ``sprt_delta_llr_error``.
    - Stop-vs-exact-LLR disagreement (check b)
      → ``sprt_stop_vs_exact_error``.
    - Any fastchess SPRT stop line at/past the round cap →
      ``sprt_stop_at_cap_error``. Note: ``roundrobin.cpp:152`` *can* fire an
      SPRT-crossing stop on the final game; registered rule treats stop-at-cap
      as INVALID conservatively anyway.

    Cap branch (finite LLR, no stop): exact LLR vs bounds; continue →
    inconclusive. Before the cap with a validated stop → that accept
    (``sprt_accept_h0`` / ``sprt_accept_h1``). Continue before the cap with
    no stop → ERROR/INVALID (never accept on the approx LLR alone).

    ``at_cap`` is ``games >= max_games`` (not ``max_games - 1``). The d7b47e8
    quirk (``updateSprtStatus`` before ``match_count_++``, roundrobin.cpp
    133/135/152) explains why many finite mid-band logs print no stop *at*
    the final game count — see ``smoke/sprt_cap_evidence/sprt_cap_finite.stdout.txt``
    (Games: 32 of 32, no SPRT-completed line) vs ``sprt_stop_early.stdout.txt``
    (Games: 18 of 64 with a real stop). It does **not** justify treating
    ``max_games - 1`` as already at the cap, and it does **not** mean a stop
    at the cap is impossible.
    """
    at_cap = int(games) >= int(max_games)
    disagree: float | None = None
    flag = False
    if (
        fastchess_llr is not None
        and not _llr_is_nonfinite(fastchess_llr)
        and not _llr_is_nonfinite(harness_llr)
    ):
        disagree = abs(float(fastchess_llr) - float(harness_llr))
        flag = disagree > SPRT_LLR_DISAGREE_TOL

    out: dict[str, Any] = {
        "harness_llr": None if _llr_is_nonfinite(harness_llr) else float(harness_llr),
        "fastchess_llr": fastchess_llr,
        "fastchess_verdict": fastchess_verdict,
        "llr_disagreement": disagree,
        "llr_disagreement_flag": flag,
        "sprt_at_cap": at_cap,
        "force_invalid": False,
        "llr_disagreement_tol": SPRT_LLR_DISAGREE_TOL,
        "stop_conflict": bool(stop_conflict),
    }

    if stop_conflict:
        out["decision"] = "invalid_run"
        out["stopped_reason"] = "sprt_stop_conflict_error"
        out["force_invalid"] = True
        out["invalid_reason"] = (
            "conflicting fastchess SPRT stop lines (both H0 and H1); "
            "run is INVALID"
        )
        return out

    # Non-finite LLR from either side → INVALID in every mode (before cap).
    if _llr_is_nonfinite(harness_llr) or _llr_is_nonfinite(fastchess_llr):
        which = []
        if _llr_is_nonfinite(harness_llr):
            which.append("exact harness")
        if _llr_is_nonfinite(fastchess_llr):
            which.append("fastchess")
        out["decision"] = "invalid_run"
        out["stopped_reason"] = "sprt_llr_nonfinite_error"
        out["force_invalid"] = True
        out["invalid_reason"] = (
            "SPRT LLR is NaN or infinite from "
            + " and ".join(which)
            + "; run is INVALID"
        )
        return out

    # ΔLLR beyond tolerance → INVALID in every path (including at the cap).
    if flag:
        out["decision"] = "invalid_run"
        out["stopped_reason"] = SPRT_DELTA_LLR_ERROR
        out["force_invalid"] = True
        out["llr_disagreement_flag"] = True
        out["invalid_reason"] = (
            f"fastchess LLR and exact harness LLR disagree by {disagree} "
            f"> tol {SPRT_LLR_DISAGREE_TOL}"
        )
        return out

    # Stop-vs-exact (check b) and anomalous stop-at-cap — still before the cap.
    if fastchess_verdict in ("accept_h0", "accept_h1"):
        if at_cap:
            out["decision"] = "invalid_run"
            out["stopped_reason"] = "sprt_stop_at_cap_error"
            out["force_invalid"] = True
            out["invalid_reason"] = (
                "fastchess SPRT stop line at or past the round cap; "
                "roundrobin.cpp:152 can fire on the final game, but registered "
                "rule treats stop-at-cap as INVALID conservatively"
            )
            return out
        reason = _stop_vs_exact_invalid(
            fastchess_verdict=fastchess_verdict,
            harness_llr=float(harness_llr),
            lower_bound=lower_bound,
            upper_bound=upper_bound,
            disagree=disagree,
            flag=False,
        )
        if reason is not None:
            out["decision"] = "invalid_run"
            out["stopped_reason"] = SPRT_STOP_VS_EXACT_ERROR
            out["force_invalid"] = True
            out["llr_disagreement_flag"] = True
            out["invalid_reason"] = reason
            return out
        # Matching stop line + exact LLR not more than SPRT_LLR_DISAGREE_TOL
        # (0.0056) inside the bound (check b passed).
        out["decision"] = fastchess_verdict
        out["stopped_reason"] = (
            SPRT_ACCEPT_H1 if fastchess_verdict == "accept_h1" else SPRT_ACCEPT_H0
        )
        return out

    # 3d: at the cap with no stop — exact LLR vs bounds only (unchanged).
    if at_cap:
        out["confirmatory_cap"] = bool(confirmatory)
        if float(harness_llr) >= float(upper_bound):
            out["decision"] = "accept_h1"
            out["stopped_reason"] = "cap_exact_llr_accept_h1"
            return out
        if float(harness_llr) <= float(lower_bound):
            out["decision"] = "accept_h0"
            out["stopped_reason"] = "cap_exact_llr_accept_h0"
            return out
        out["decision"] = "inconclusive"
        out["stopped_reason"] = "truncate_inconclusive"
        return out

    # No stop line before the cap → INVALID. Never accept on approx LLR alone.
    out["decision"] = "invalid_run"
    out["stopped_reason"] = "sprt_continue_before_cap_error"
    out["force_invalid"] = True
    out["invalid_reason"] = (
        "SPRT still in continue before the round cap with no fastchess H0/H1 stop; "
        "recorded as ERROR/INVALID (never a silent verdict; approx LLR alone "
        "cannot accept)"
    )
    return out


def build_per_move_log(engine_log: str, out_jsonl: pathlib.Path) -> list[dict[str, Any]]:
    pos: dict[str, str] = {}
    pending_go: dict[str, str] = {}
    rows: list[dict[str, Any]] = []
    for line in engine_log.splitlines():
        pm = ENGINE_POSITION_RE.search(line)
        if pm:
            eng = pm.group(1)
            if pm.group(2) is not None:
                fen = pm.group(2).strip()
                moves = (pm.group(3) or "").strip()
                pos[eng] = fen if not moves else f"{fen} moves {moves}"
            else:
                moves = (pm.group(3) or "").strip()
                pos[eng] = "startpos" if not moves else f"startpos moves {moves}"
            continue
        if ENGINE_GO_RE.search(line):
            eng = ENGINE_GO_RE.search(line).group(1)
            pending_go[eng] = pos.get(eng, "")
            continue
        tm = ENGINE_TELEMETRY_RE.search(line)
        if tm:
            eng = tm.group(1)
            rows.append(
                {
                    "engine": eng,
                    "position": pending_go.get(eng) or pos.get(eng, ""),
                    "level": int(tm.group(2)),
                    "param_hash": tm.group(3),
                    "evaluations": int(tm.group(4)),
                    "nodes": int(tm.group(5)),
                    "seldepth": int(tm.group(6)),
                    "budget_exhausted": tm.group(7) == "1",
                }
            )
            continue
        bm = ENGINE_BEST_RE.search(line)
        if bm and rows and rows[-1].get("engine") == bm.group(1) and "bestmove" not in rows[-1]:
            rows[-1]["bestmove"] = bm.group(2)
    with out_jsonl.open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")
    return rows


def records_from_move_log(rows: list[dict[str, Any]]) -> list[MoveRecord]:
    return [
        MoveRecord(
            engine=r.get("engine"),
            level=int(r["level"]),
            param_hash=r["param_hash"],
            evaluations=int(r["evaluations"]),
            nodes=int(r["nodes"]),
            seldepth=int(r["seldepth"]),
            budget_exhausted=bool(r["budget_exhausted"]),
        )
        for r in rows
    ]


def replay_budget_check(
    rows: list[dict[str, Any]],
    *,
    level: int,
    min_positions: int = 1000,
    nodes: int = PRIMARY_NODES,
    engine_name: str | None = None,
    extra_options: dict[str, Any] | None = None,
    nabla_bin: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Replay ≥min_positions with the given Param_* options; require no exhaustion."""
    candidates = [
        r
        for r in rows
        if r.get("position")
        and r.get("level") == level
        and (r["position"].startswith("startpos") or "/" in r["position"])
        and (engine_name is None or r.get("engine") == engine_name)
    ]
    seen: set[str] = set()
    uniq: list[dict[str, Any]] = []
    for r in candidates:
        p = r["position"]
        if p in seen:
            continue
        seen.add(p)
        uniq.append(r)
    sample = uniq[: max(min_positions, 0)]
    label = engine_name or "any"
    if len(sample) < min_positions:
        return {
            "ok": False,
            "engine": label,
            "reason": (
                f"only {len(sample)} positions available for replay of {label} "
                f"(need {min_positions})"
            ),
            "sampled": len(sample),
            "available": len(uniq),
        }

    binary = pathlib.Path(nabla_bin) if nabla_bin else NABLA
    proc = subprocess.Popen(
        [str(binary)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    cmds = [
        "uci",
        f"setoption name Level value {level}",
        "setoption name Temperature value 0",
        "setoption name Telemetry value true",
    ]
    for k, v in (extra_options or {}).items():
        if str(k).startswith("Param_"):
            cmds.append(f"setoption name {k} value {v}")
    cmds.append("isready")
    for r in sample:
        pos = r["position"].strip()
        if pos.startswith("startpos"):
            cmds += [f"position {pos}", f"go nodes {nodes}"]
        else:
            fen = pos.split(" moves ")[0].strip()
            rest = ""
            if " moves " in pos:
                rest = " moves " + pos.split(" moves ", 1)[1]
            cmds += [f"position fen {fen}{rest}", f"go nodes {nodes}"]
    cmds.append("quit")
    out, _ = proc.communicate("\n".join(cmds) + "\n", timeout=max(300, len(sample) // 2))
    exhausted = len(re.findall(r"budget_exhausted=1", out))
    legacy = out.count("node budget reached")
    info_errors = len(_INFO_STRING_ERROR_RE.findall(out))
    return {
        "ok": exhausted == 0 and legacy == 0 and info_errors == 0,
        "engine": label,
        "sampled": len(sample),
        "budget_exhausted_count": exhausted,
        "legacy_budget_strings": legacy,
        "info_string_error_count": info_errors,
        "nodes": nodes,
        "level": level,
        "extra_options": {
            k: v for k, v in (extra_options or {}).items() if str(k).startswith("Param_")
        },
    }


def path_is_git_tracked(path: pathlib.Path) -> bool:
    """True if ``path`` is a tracked file in the Nabla git worktree."""
    try:
        rel = path.resolve().relative_to(ROOT.resolve())
    except ValueError:
        return False
    try:
        subprocess.check_output(
            ["git", "ls-files", "--error-unmatch", str(rel)],
            cwd=ROOT,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


def assert_not_git_tracked(path: pathlib.Path) -> None:
    """Refuse to write/rename a tracked path (N1: would dirty the next A′/σ/H5)."""
    if path_is_git_tracked(path):
        raise RuntimeError(
            f"refuse to modify tracked harness output {path}; "
            f"live runs write under {RUN_DIR} (gitignored), not committed stand-ins"
        )


def rename_to_superseded(path: pathlib.Path, stem: str) -> str:
    """Rename ``path`` to ``<stem>.superseded-<timestamp>[-n].json`` (never delete)."""
    assert_not_git_tracked(path)
    d = path.parent
    ts = time.strftime("%Y%m%dT%H%M%S")
    ms = int(time.time() * 1000) % 1000
    counter = 0
    while True:
        suffix = f"{ts}-{ms:03d}" if counter == 0 else f"{ts}-{ms:03d}-{counter}"
        dest = d / f"{stem}.superseded-{suffix}.json"
        if not dest.exists():
            break
        counter += 1
    path.rename(dest)
    return str(dest)


def supersede_opposite_outcome(
    stem: str,
    *dirs: pathlib.Path,
    usable: bool,
) -> list[str]:
    """Move opposite-state (and any prior same-state) files to superseded/ (N1)."""
    moved: list[str] = []
    out_name = f"{stem}.json" if usable else f"{stem}.INVALID.json"
    opposite_name = f"{stem}.INVALID.json" if usable else f"{stem}.json"
    for d in dirs:
        if d is None:
            continue
        d = pathlib.Path(d)
        d.mkdir(parents=True, exist_ok=True)
        opposite = d / opposite_name
        target = d / out_name
        assert_not_git_tracked(target)
        if opposite.is_file():
            moved.append(rename_to_superseded(opposite, stem))
        if target.is_file():
            moved.append(rename_to_superseded(target, stem))
    return moved


def write_run_outcome_files(
    stem: str,
    *dirs: pathlib.Path,
    usable: bool,
    body: str,
) -> None:
    """Write ``<stem>.json`` or ``.INVALID.json`` under each dir (tracked paths refused)."""
    out_name = f"{stem}.json" if usable else f"{stem}.INVALID.json"
    for d in dirs:
        if d is None:
            continue
        d = pathlib.Path(d)
        d.mkdir(parents=True, exist_ok=True)
        target = d / out_name
        assert_not_git_tracked(target)
        target.write_text(body, encoding="utf-8")


def finalize_run_outcome(
    stem: str,
    *dirs: pathlib.Path,
    usable: bool,
    body: str,
) -> list[str]:
    """Write this run's outcome and move the opposite-state file aside (N1).

    Symmetric for every mode (A′/σ/H5/exploratory):
    - success keeps ``<stem>.json`` and supersedes any older ``.INVALID.json``;
    - INVALID keeps ``<stem>.INVALID.json`` and supersedes any older ``.json``.
    Never deletes. Never touches a git-tracked path.
    """
    moved = supersede_opposite_outcome(stem, *dirs, usable=usable)
    write_run_outcome_files(stem, *dirs, usable=usable, body=body)
    return moved


def supersede_existing_usable(tag: str, *dirs: pathlib.Path) -> list[str]:
    """Backward-compat: supersede usable ``<tag>.json`` only (prefer ``finalize_run_outcome``)."""
    moved: list[str] = []
    for d in dirs:
        if d is None:
            continue
        good = pathlib.Path(d) / f"{tag}.json"
        if good.is_file():
            moved.append(rename_to_superseded(good, tag))
    return moved


def param_hashes_diverge(
    ph_by_engine: dict[str, list[str]], eng_a: str, eng_b: str
) -> bool:
    a = set(ph_by_engine.get(eng_a, []) or [])
    b = set(ph_by_engine.get(eng_b, []) or [])
    return bool(a) and bool(b) and a.isdisjoint(b)


def tag_pgn(
    pgn_path: pathlib.Path,
    *,
    param_hash: str,
    binary_hash: str,
    fc_version: str,
    book_hash: str,
    track: str,
    elo_model: str,
) -> None:
    if not pgn_path.exists():
        return
    text = pgn_path.read_text(encoding="utf-8", errors="replace")
    tags = (
        f'[NablaParamHash "{param_hash}"]\n'
        f'[NablaBinarySHA256 "{binary_hash}"]\n'
        f'[FastchessVersion "{fc_version}"]\n'
        f'[OpeningBookSHA256 "{book_hash}"]\n'
        f'[NablaTrack "{track}"]\n'
        f'[NablaEloModel "{elo_model}"]\n'
    )
    parts = re.split(r'(?=\[Event ")', text)
    out: list[str] = []
    for part in parts:
        if not part.strip():
            continue
        if part.lstrip().startswith("[Event "):
            lines = part.splitlines(keepends=True)
            out.append(lines[0])
            out.append(tags)
            out.extend(lines[1:])
        else:
            out.append(part)
    pgn_path.write_text("".join(out), encoding="utf-8")


def _split_pgn_games(text: str) -> list[str]:
    return [p for p in re.split(r'(?=\[Event ")', text) if p.strip()]


def export_refused_nonreal_reason(
    *,
    inject_used: bool,
    games: int,
    pgn_text: str | None,
) -> str | None:
    """Refuse registered-store export for inject/empty/zero-game runs (PL C)."""
    if inject_used:
        return "export_refused_nonreal_run"
    if int(games) < 1:
        return "export_refused_nonreal_run"
    if pgn_text is not None and len(_split_pgn_games(pgn_text)) < 1:
        return "export_refused_nonreal_run"
    return None


def post_run_validate(
    *,
    pgn_path: pathlib.Path,
    engine_log: str,
    move_rows: list[dict[str, Any]],
    expected_level: int,
    opening_start_1based: int,
    require_pgn: bool = False,
    pgn_text: str | None = None,
    expected_games: int | None = None,
) -> dict[str, Any]:
    """A1-rev1: any time forfeit OR L2→L1 demotion ⇒ run invalid.

    L2→L1 demotion detection only applies when ``expected_level == 2``. At Level 1
    (H5 / σ_pg default) the gate cannot fire: telemetry ``level=1`` is the
    expected Level, not a demotion. See also docs/research/harness-registration.md.

    When ``require_pgn`` is True (non-inject runs), a missing PGN fails closed
    with ``invalid_reason=pgn_missing``. ``pgn_text`` may supply in-memory PGN
    (e.g. before compress_cull deletes the raw, or for >5 MiB scans).

    When ``expected_games`` is set (from gsprt/fastchess), the PGN game count
    must match or the run is INVALID ``pgn_game_count_mismatch`` (empty or
    truncated PGN included).
    """
    del engine_log  # reserved for future log-based gates
    forfeits: list[dict[str, Any]] = []
    demotions: list[dict[str, Any]] = []
    empty_post = {
        "time_forfeit_count": 0,
        "time_forfeit_opening_indices": [],
        "time_forfeits": [],
        "l2_to_l1_demotion_count": 0,
        "l2_to_l1_demotions_sample": [],
    }

    text: str | None = pgn_text
    if text is None and pgn_path.exists():
        text = pgn_path.read_text(encoding="utf-8", errors="replace")
    if text is None:
        if require_pgn:
            return {
                "ok": False,
                **empty_post,
                "invalid_reason": "pgn_missing",
                "pgn_game_count": None,
                "expected_games": expected_games,
            }
        games_list: list[str] = []
    else:
        games_list = _split_pgn_games(text)
        if expected_games is not None and len(games_list) != int(expected_games):
            return {
                "ok": False,
                **empty_post,
                "invalid_reason": "pgn_game_count_mismatch",
                "pgn_game_count": len(games_list),
                "expected_games": int(expected_games),
            }
        for i, g in enumerate(games_list):
            if _TIME_FORFEIT_RE.search(g):
                # Opening index: games come in colour-reversed pairs.
                pair_i = i // 2
                opening_idx = opening_start_1based + pair_i
                forfeits.append(
                    {
                        "game_index_0based": i,
                        "pair_index_0based": pair_i,
                        "opening_index_1based": opening_idx,
                    }
                )

    # L2→L1 demotion: telemetry level=1 when expected_level==2 only.
    # At L1 this branch is intentionally skipped (cannot fire).
    if expected_level == 2:
        for i, r in enumerate(move_rows):
            if int(r.get("level", expected_level)) == 1:
                demotions.append(
                    {
                        "move_log_index": i,
                        "engine": r.get("engine"),
                        "position": r.get("position", "")[:120],
                        "level": 1,
                    }
                )
    invalid = bool(forfeits) or bool(demotions)
    return {
        "ok": not invalid,
        "time_forfeit_count": len(forfeits),
        "time_forfeit_opening_indices": sorted(
            {f["opening_index_1based"] for f in forfeits}
        ),
        "time_forfeits": forfeits,
        "l2_to_l1_demotion_count": len(demotions),
        "l2_to_l1_demotions_sample": demotions[:50],
        "pgn_game_count": len(games_list) if text is not None else None,
        "expected_games": expected_games,
        "invalid_reason": (
            None
            if not invalid
            else (
                "time_forfeit"
                if forfeits and not demotions
                else "l2_to_l1_demotion"
                if demotions and not forfeits
                else "time_forfeit_and_l2_to_l1_demotion"
            )
        ),
    }


def run_match(
    tag: str,
    eng_a: EngineConfig,
    eng_b: EngineConfig,
    *,
    level: int,
    book: pathlib.Path,
    seed: int,
    rounds: int,
    elo0: float,
    elo1: float,
    alpha: float,
    beta: float,
    elo_model: str,
    label: str,
    opening_order: str,
    confirmatory: bool,
    expected_param_hash: str,
    nodes: int = PRIMARY_NODES,
    concurrency: int = CONCURRENCY,
    do_replay: bool = True,
    replay_min_positions: int | None = None,
    opening_start_1based: int = 1,
    slice_end: int | None = None,
    enforce_h5_cap: bool = False,
    game_screened_builds_k: int = 1,
    nodes_only: bool = True,
    abort_on_structural_fail: bool = True,
    require_param_hash_divergence: bool = True,
    expected_hashes_by_engine: dict[str, str] | None = None,
    require_fastchess_183_gate: bool = True,
    allow_fastchess_sha_mismatch: bool = False,
    write_summary_json: bool = True,
    inject: dict[str, Any] | None = None,
    registered: bool = False,
    run_started_at: str | None = None,
) -> dict[str, Any]:
    """Run a primary-track match.

    A1-rev1: confirmatory and sigma are ``nodes_only=True`` (no tc=). Any
    structural FAIL (budget_exhausted, seldepth breach, missing telemetry,
    ``info string error``, tuned==baseline hash, expected-hash mismatch) or
    post-run FAIL (time forfeit, L2→L1 demotion) aborts with non-zero via raise.

    ``registered=True`` (H5 / σ) forces export under the registered store path
    (``DEFAULT_PGN_EXPORT_DIR``). Non-registered runs cannot count for H5 or σ
    and need an explicit export dir for phase-3+ (F5).

    ``write_summary_json=False`` skips writing ``<tag>.json`` / ``.INVALID.json``
    (σ uses this so the spread check can run before any usable JSON is written).

    ``inject`` is test-only and requires ``NABLA_HARNESS_TEST_INJECT=1``.
    ``require_param_hash_divergence`` defaults True; determinism must pass False.
    ``run_started_at`` is an opaque token (ISO timestamp) written into the
    result so wrappers can match this run's INVALID before annotating (F4).
    """
    inject_used = inject is not None
    if inject_used and os.environ.get(HARNESS_TEST_INJECT_ENV) != "1":
        raise RuntimeError(
            "run_match inject=… is test-only; set NABLA_HARNESS_TEST_INJECT=1"
        )
    if run_started_at is None:
        run_started_at = datetime.now(timezone.utc).isoformat()
    # F2: refuse before any H5 gate so the label cannot sneak into confirmatory.
    if confirmatory and label == "sigma_pg":
        raise RuntimeError(
            "sigma_pg label refused inside confirmatory/H5 runs "
            "(σ exemption cannot apply to H5)"
        )

    ensure_dirs()
    if confirmatory:
        assert_confirmatory_order(opening_order)
        require_h5_ready()
        enforce_h5_cap = True
        opening_start_1based = 1
        nodes_only = True
        do_replay = True
        if replay_min_positions is None:
            replay_min_positions = 1000
        require_param_hash_divergence = True
        require_fastchess_183_gate = True

    if enforce_h5_cap:
        assert_h5_rounds(rounds)

    n_book = count_book_positions(book)
    end = slice_end if slice_end is not None else n_book
    assert_no_wrap(start_1based=opening_start_1based, rounds=rounds, slice_end=end)

    alpha_eff = confirmatory_alpha(alpha, game_screened_builds_k) if confirmatory else alpha

    out_dir = ART_DIR / tag
    out_dir.mkdir(parents=True, exist_ok=True)
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    pgn_path = out_dir / f"{tag}.pgn"
    log_path = out_dir / f"{tag}.log"
    moves_path = out_dir / f"{tag}.moves.jsonl"
    llr_path = out_dir / f"{tag}.llr.jsonl"
    # Live result mirror: gitignored RUN_DIR (never tracked RES_DIR stand-ins).
    res_dir = RUN_DIR

    binary_hash = "0" * 64 if inject_used else sha256_file(NABLA)
    book_hash = sha256_file(book) if book.exists() else "0" * 64
    fc_meta: dict[str, Any] = {}
    if inject_used:
        fc_ver = "inject"
    elif require_fastchess_183_gate:
        fc_meta = require_fastchess_183(allow_sha_mismatch=allow_fastchess_sha_mismatch)
        fc_ver = fc_meta["fastchess_version"]
    else:
        fc_ver = fastchess_version()

    tc_arg: str | None = None if nodes_only else None
    if not inject_used:
        args_a = engine_fastchess_args(eng_a, track=PRIMARY_TRACK, tc=tc_arg, nodes=nodes)
        args_b = engine_fastchess_args(eng_b, track=PRIMARY_TRACK, tc=tc_arg, nodes=nodes)
        for args, eng in ((args_a, eng_a), (args_b, eng_b)):
            if eng.kind != "nabla":
                continue
            joined = " ".join(args)
            if f"nodes={nodes}" not in joined:
                raise RuntimeError(f"missing nodes={nodes}: {joined}")
            if nodes_only and "tc=" in joined:
                raise RuntimeError(
                    f"A1-rev1: confirmatory/sigma/primary nodes-only forbids tc=: {joined}"
                )
    else:
        args_a, args_b = [], []

    fmt = "epd" if ".epd" in book.name else "pgn"
    cfg = GSPRTConfig(
        elo0=elo0,
        elo1=elo1,
        alpha=alpha_eff,
        beta=beta,
        elo_model=elo_model,
        max_games=rounds * 2,
    )

    cmd = [
        str(FASTCHESS),
        *args_a,
        *args_b,
        "-openings",
        f"file={book}",
        f"format={fmt}",
        f"order={opening_order}",
        f"start={opening_start_1based}",
        "-srand",
        str(seed),
        "-rounds",
        str(rounds),
        "-games",
        "2",
        "-concurrency",
        str(concurrency),
        "-pgnout",
        f"file={pgn_path}",
        "append=false",
        "nodes=true",
        "-sprt",
        f"elo0={elo0}",
        f"elo1={elo1}",
        f"alpha={alpha_eff}",
        f"beta={beta}",
        f"model={elo_model}",
        "-log",
        f"file={log_path}",
        "level=info",
        "compress=false",
        "realtime=false",
        "engine=true",
    ]

    print(
        f"[harness] {tag}: {eng_a.name} vs {eng_b.name} track={PRIMARY_TRACK} "
        f"tc=None nodes={nodes} rounds={rounds} games=2 order={opening_order} "
        f"start={opening_start_1based} book={book.name} "
        f"sprt=[{elo0},{elo1}] model={elo_model} α={alpha_eff} β={beta} label={label} "
        f"LLR_bounds=[{cfg.lower_bound:.4f},{cfg.upper_bound:.4f}]",
        flush=True,
    )
    t0 = time.perf_counter()
    if inject_used:
        assert inject is not None
        pgn_path.write_text(str(inject.get("pgn", "")), encoding="utf-8")
        log_path.write_text(str(inject.get("log", "")), encoding="utf-8")
        stdout = str(inject.get("stdout", ""))
        elapsed = time.perf_counter() - t0
    else:
        env = {**__import__("os").environ, "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=str(out_dir))
        elapsed = time.perf_counter() - t0
        stdout = proc.stdout + "\n" + proc.stderr
        if proc.returncode != 0 and "Games:" not in stdout:
            raise RuntimeError(f"fastchess failed ({proc.returncode}):\n{stdout[-1500:]}")
    (out_dir / f"{tag}.stdout.txt").write_text(stdout, encoding="utf-8")

    summary = parse_fastchess_summary(stdout)
    fc_sprt = parse_fastchess_sprt(stdout)
    gsprt = GSPRT(config=cfg)
    gsprt.ptnml = list(summary["ptnml"])
    gsprt.wins, gsprt.losses, gsprt.draws = summary["wins"], summary["losses"], summary["draws"]
    gsprt.recompute()
    gsprt_sum = gsprt.summary()
    gsprt_sum["label"] = label
    gsprt_sum["llr_bounds"] = [cfg.lower_bound, cfg.upper_bound]
    gsprt_sum["confirmatory"] = confirmatory
    gsprt_sum["alpha_nominal"] = alpha
    gsprt_sum["alpha_effective"] = alpha_eff
    gsprt_sum["game_screened_builds_k"] = game_screened_builds_k
    # Keep the exact harness LLR; before-cap H0/H1 follow fastchess unless Δ>tol.
    gsprt_sum["harness_decision"] = gsprt.decision.value
    verdict = resolve_sprt_verdict(
        fastchess_verdict=fc_sprt["fastchess_verdict"],
        fastchess_llr=fc_sprt["fastchess_llr"],
        harness_llr=float(gsprt.llr),
        games=int(summary["games"]),
        max_games=int(rounds) * 2,
        lower_bound=float(cfg.lower_bound),
        upper_bound=float(cfg.upper_bound),
        confirmatory=confirmatory,
        stop_conflict=bool(fc_sprt.get("fastchess_stop_conflict")),
    )
    # F2 / L6: σ exemption only for non-finite LLR with elo±1000 and
    # confirmatory=False. The exact harness LLR at elo ±1000 is always NaN, so
    # every σ-shaped run takes this exemption and skips the SPRT gates. That is
    # acceptable for σ measurement only; H5 refuses the sigma_pg label above.
    sigma_exempt = (
        label == "sigma_pg"
        and not confirmatory
        and float(elo0) == -1000.0
        and float(elo1) == 1000.0
        and (
            _llr_is_nonfinite(fc_sprt.get("fastchess_llr"))
            or _llr_is_nonfinite(float(gsprt.llr))
        )
    )
    if sigma_exempt:
        verdict = {
            **verdict,
            "force_invalid": False,
            "decision": "sigma_measurement",
            "stopped_reason": "sigma_measurement_exempt_from_sprt_gate",
            "sprt_gate_exempt": True,
            "invalid_reason": None,
        }
    gsprt_sum["decision"] = verdict["decision"]
    gsprt_sum["stopped_reason"] = verdict["stopped_reason"]
    gsprt_sum["harness_llr"] = verdict["harness_llr"]
    gsprt_sum["fastchess_llr"] = verdict["fastchess_llr"]
    gsprt_sum["fastchess_verdict"] = verdict["fastchess_verdict"]
    gsprt_sum["llr_disagreement"] = verdict["llr_disagreement"]
    gsprt_sum["llr_disagreement_flag"] = verdict["llr_disagreement_flag"]
    gsprt_sum["llr_disagreement_tol"] = verdict.get("llr_disagreement_tol")
    gsprt_sum["sprt_at_cap"] = verdict["sprt_at_cap"]
    gsprt_sum["fastchess_stop_conflict"] = bool(fc_sprt.get("fastchess_stop_conflict"))
    gsprt_sum["sprt_gate_exempt"] = bool(verdict.get("sprt_gate_exempt"))
    if verdict.get("invalid_reason"):
        gsprt_sum["sprt_invalid_reason"] = verdict["invalid_reason"]

    if verdict["decision"] == "inconclusive" and confirmatory:
        elo, lo, hi = pentanomial_elo_ci(gsprt.ptnml, confidence=0.9875)
        gsprt_sum["ci_98_75_information_only"] = {
            "elo": None if elo is None else round(elo, 2),
            "ci": None if lo is None else [round(lo, 2), round(hi, 2)],
            "confidence": 0.9875,
            "pass_rule": False,
            "note": H5_SPRT["truncation"]["fallback_detail"],
        }

    sprt_force_invalid = bool(verdict.get("force_invalid"))

    llr_path.write_text(
        "\n".join(
            json.dumps({"line": ln.strip()})
            for ln in stdout.splitlines()
            if "LLR" in ln or "SPRT" in ln or "Ptnml" in ln
        )
        + "\n"
        + json.dumps({"final": gsprt_sum})
        + "\n",
        encoding="utf-8",
    )

    log_blob = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
    move_rows = build_per_move_log(log_blob, moves_path)
    records = records_from_move_log(move_rows)

    if pgn_path.exists() and not inject_used:
        tag_pgn(
            pgn_path,
            param_hash=expected_param_hash,
            binary_hash=binary_hash,
            fc_version=fc_ver,
            book_hash=book_hash,
            track=PRIMARY_TRACK,
            elo_model=elo_model,
        )

    # H1: forfeit scan BEFORE compress_cull (raw may be deleted after zst verify).
    # Covers H5-size PGNs (>5 MiB) as well as small runs. Missing PGN fails closed
    # when not inject. L3: cross-check PGN game count vs gsprt.games.
    pgn_text_for_validate: str | None = None
    if pgn_path.exists():
        pgn_text_for_validate = pgn_path.read_text(
            encoding="utf-8", errors="replace"
        )
    expected_games = int(summary["games"])
    # Inject unit tests often use an empty PGN; skip count there. Production
    # (require_pgn) and non-empty inject PGNs always cross-check.
    count_games: int | None
    if inject_used and (
        pgn_text_for_validate is None or not str(pgn_text_for_validate).strip()
    ):
        count_games = None
    else:
        count_games = expected_games
    post = post_run_validate(
        pgn_path=pgn_path,
        engine_log=log_blob,
        move_rows=move_rows,
        expected_level=level,
        opening_start_1based=opening_start_1based,
        require_pgn=not inject_used,
        pgn_text=pgn_text_for_validate,
        expected_games=count_games,
    )
    if not post["ok"]:
        gsprt_sum["decision"] = "invalid_run"
        gsprt_sum["stopped_reason"] = "post_run_validator_" + str(post["invalid_reason"])
        gsprt_sum["post_run_validator"] = post

    from .structural import option_diff_allowed

    opt_fail = option_diff_allowed(eng_a.options, eng_b.options)
    # N1: expected hashes are binding. Prefer per-engine map; else single expected.
    allowed_hashes: set[str] | None
    if expected_hashes_by_engine:
        allowed_hashes = set(expected_hashes_by_engine.values())
    else:
        allowed_hashes = {expected_param_hash}

    structural = check_structural(
        records,
        expected_level=level,
        expected_param_hash=expected_param_hash,
        baseline_binary_sha256=binary_hash,
        candidate_binary_sha256=binary_hash,
        baseline_options=eng_a.options,
        candidate_options=eng_b.options,
        allowed_param_hashes=allowed_hashes,
    )
    if opt_fail:
        structural.failures.extend(opt_fail)
        structural.passed = False

    # S-1b (c): any engine "info string error" ⇒ structural FAIL ⇒ INVALID only.
    info_error_hits = len(_INFO_STRING_ERROR_RE.findall(log_blob)) + len(
        _INFO_STRING_ERROR_RE.findall(stdout)
    )
    if info_error_hits:
        structural.failures.append(
            f"engine info string error ({info_error_hits} hits) — "
            "invalid/unknown UCI option or value"
        )
        structural.passed = False
    structural.details["info_string_error_count"] = info_error_hits

    # Per-engine param hashes from telemetry (baseline vs tuned).
    ph_by_engine: dict[str, list[str]] = {}
    for row in move_rows:
        eng = str(row.get("engine") or "")
        ph = str(row.get("param_hash") or "")
        if eng and ph:
            ph_by_engine.setdefault(eng, [])
            if ph not in ph_by_engine[eng]:
                ph_by_engine[eng].append(ph)

    # S-1b (d): tuned telemetry param_hash must differ from baseline.
    if require_param_hash_divergence:
        if not param_hashes_diverge(ph_by_engine, eng_a.name, eng_b.name):
            structural.failures.append(
                f"tuned param_hash equals baseline "
                f"(by_engine={ph_by_engine}); refuse usable sigma/H5 result"
            )
            structural.passed = False

    # N1: binding expected-hash check per engine (H5 tuned / σ baseline+tuned).
    if expected_hashes_by_engine:
        for eng_name, want in expected_hashes_by_engine.items():
            got = ph_by_engine.get(eng_name) or []
            if want not in got or set(got) != {want}:
                structural.failures.append(
                    f"expected_param_hash mismatch for {eng_name}: "
                    f"want {want}, got {got}"
                )
                structural.passed = False
    elif records:
        # Single declared hash must match every telemetry record.
        bad = [r for r in records if r.param_hash != expected_param_hash]
        if bad:
            structural.failures.append(
                f"expected_param_hash={expected_param_hash} not matched on "
                f"{len(bad)}/{len(records)} moves"
            )
            structural.passed = False

    replay = None
    if do_replay and move_rows and not inject_used:
        if replay_min_positions is not None:
            min_pos = replay_min_positions
        elif confirmatory:
            min_pos = 1000
        else:
            min_pos = min(1000, max(1, len(move_rows)))
        opt_a = {k: v for k, v in eng_a.options.items() if str(k).startswith("Param_")}
        opt_b = {k: v for k, v in eng_b.options.items() if str(k).startswith("Param_")}
        replay_a = replay_budget_check(
            move_rows,
            level=level,
            min_positions=min_pos,
            nodes=nodes,
            engine_name=eng_a.name,
            extra_options=opt_a,
        )
        replay_b = replay_budget_check(
            move_rows,
            level=level,
            min_positions=min_pos,
            nodes=nodes,
            engine_name=eng_b.name,
            extra_options=opt_b,
        )
        replay = {
            "ok": bool(replay_a.get("ok")) and bool(replay_b.get("ok")),
            "baseline": replay_a,
            "tuned": replay_b,
            "min_positions": min_pos,
        }
        if not replay["ok"]:
            structural.failures.append(f"replay_budget_check failed: {replay}")
            structural.passed = False
        structural.details["replay"] = replay

    exhausted = sum(1 for r in records if r.budget_exhausted)
    if exhausted:
        structural.failures.append(f"budget_exhausted on {exhausted} logged moves")
        structural.passed = False

    # Compress/cull AFTER post_run_validate so forfeits are never skipped when
    # the raw PGN is deleted. Cull also runs for inject when a PGN was written
    # (tests must cover forfeit+cull). Phase-3+ export uses a unique run-id.
    # F5: registered → constant store; else only an explicit NABLA_PGN_EXPORT_DIR.
    _phase = resolve_bench_phase()
    _export_dir: pathlib.Path | None
    if registered:
        _export_dir = DEFAULT_PGN_EXPORT_DIR
    else:
        _export_dir = resolve_pgn_export_dir(None)
    export_run_id = make_pgn_export_run_id(tag, binary_hash)
    refuse_export = export_refused_nonreal_reason(
        inject_used=inject_used,
        games=int(summary["games"]),
        pgn_text=pgn_text_for_validate,
    )
    allow_export = refuse_export is None
    export_skip_reason = refuse_export
    # L1/L-b: unregistered INVALID (structural, post, or SPRT) must not export.
    # sprt_force_invalid is already known here (final verdict inputs).
    unregistered_invalid = (not registered) and (
        (not bool(structural.passed))
        or (not bool(post.get("ok")))
        or bool(sprt_force_invalid)
    )
    if unregistered_invalid:
        allow_export = False
        export_skip_reason = "export_refused_unregistered_invalid"
    pgn_meta: dict[str, Any] = {}
    log_meta: dict[str, Any] = {}
    moves_meta: dict[str, Any] = {}
    if pgn_path.exists():
        pgn_meta = compress_cull(
            pgn_path,
            "pgn",
            run_id=export_run_id,
            phase=_phase,
            export_dir=_export_dir,
            require_registered_store=bool(registered),
            allow_export=allow_export,
            export_skip_reason=export_skip_reason,
        )
    if log_path.exists():
        log_meta = compress_cull(log_path, "log", run_id=tag, phase=_phase)
    if moves_path.exists():
        moves_meta = compress_cull(
            moves_path, "moves_jsonl", run_id=tag, phase=_phase
        )

    # L5: any artifact zst verify failure → INVALID (check pgn, log, moves).
    zst_verify_failed = False
    for meta in (pgn_meta, log_meta, moves_meta):
        if meta and meta.get("zst_verified") is False:
            zst_verify_failed = True
            break
    if zst_verify_failed:
        structural.failures.append("zst_verify_failed")
        structural.passed = False
        gsprt_sum["decision"] = "invalid_run"
        gsprt_sum["stopped_reason"] = "zst_verify_failed"

    # PL C: inject/empty/zero-game must never land in the registered store.
    export_refused = False
    if registered and refuse_export is not None:
        export_refused = True
        structural.failures.append(refuse_export)
        structural.passed = False
        gsprt_sum["decision"] = "invalid_run"
        gsprt_sum["stopped_reason"] = refuse_export

    # L4: registered runs must have actually exported the PGN.
    pgn_export_missing = False
    if (
        registered
        and not export_refused
        and not zst_verify_failed
        and not pgn_meta.get("pgn_export")
    ):
        pgn_export_missing = True
        structural.failures.append("pgn_export_missing")
        structural.passed = False
        gsprt_sum["decision"] = "invalid_run"
        gsprt_sum["stopped_reason"] = "pgn_export_missing"

    if sprt_force_invalid:
        structural.failures.append(
            gsprt_sum.get("sprt_invalid_reason")
            or "SPRT continue before round cap (ERROR/INVALID)"
        )
        structural.passed = False

    # Dual-write: registered export stays INVALID until evidence is FINALIZED.
    evidence_pending = bool(
        registered
        and pgn_meta.get("evidence_status") == EVIDENCE_STATUS_PENDING
    )
    if evidence_pending:
        structural.failures.append("evidence_pending_finalize")
        structural.passed = False
        gsprt_sum["decision"] = "invalid_run"
        gsprt_sum["stopped_reason"] = "evidence_pending_finalize"

    usable = (
        bool(structural.passed)
        and bool(post["ok"])
        and not zst_verify_failed
        and not pgn_export_missing
        and not export_refused
        and not evidence_pending
    )
    if not usable:
        gsprt_sum["decision"] = "invalid_run"
        if zst_verify_failed:
            gsprt_sum["stopped_reason"] = "zst_verify_failed"
        elif export_refused:
            gsprt_sum["stopped_reason"] = str(refuse_export)
        elif pgn_export_missing:
            gsprt_sum["stopped_reason"] = "pgn_export_missing"
        elif sprt_force_invalid and post["ok"]:
            # Keep resolve_sprt_verdict's *_error reason; only label a true
            # continue-below-cap when no SPRT error reason is already set.
            existing = str(gsprt_sum.get("stopped_reason") or "")
            if not existing.endswith("_error"):
                gsprt_sum["stopped_reason"] = "sprt_continue_before_cap_error"
        elif not structural.passed and post["ok"]:
            gsprt_sum["stopped_reason"] = "structural_fail"

    result = {
        "tag": tag,
        "usable": usable,
        "not_for_N": not usable,
        "track": PRIMARY_TRACK,
        "label": label,
        "confirmatory": confirmatory,
        "registered": bool(registered),
        "run_started_at": run_started_at,
        "engine_a": eng_a.name,
        "engine_b": eng_b.name,
        "engine_a_options": eng_a.options,
        "engine_b_options": eng_b.options,
        "level": level,
        "tc": None,
        "nodes": nodes,
        "nodes_only": nodes_only,
        "book": book.name,
        "opening_start_1based": opening_start_1based,
        "slice_end": end,
        "book_sha256": book_hash,
        "book_positions": n_book,
        "opening_order": opening_order,
        "seed": seed,
        "rounds": rounds,
        "games_per_round": 2,
        "threads": THREADS,
        "hash_mb": HASH_MB,
        "concurrency": concurrency,
        "adjudication": "none",
        "binary_sha256": binary_hash,
        "param_hash": expected_param_hash,
        "param_hash_by_engine": ph_by_engine,
        "expected_hashes_by_engine": expected_hashes_by_engine,
        "fastchess_version": fc_ver,
        "fastchess": {**summary, **fc_meta},
        "wall_s": round(elapsed, 2),
        "cmd": cmd if not inject_used else ["<inject>"],
        "inject_used": inject_used,
        "gsprt": gsprt_sum,
        "pgn": pgn_meta,
        "log": log_meta,
        "moves_log": moves_meta,
        "telemetry_moves": len(records),
        "budget_exhausted_moves": exhausted,
        "structural": structural.to_dict(),
        "replay": replay,
        "post_run_validator": post,
        "llr_log": str(llr_path),
    }
    # Order-aware supersession (N1): keep this run's outcome; move the opposite aside.
    superseded: list[str] = []
    if write_summary_json:
        superseded = supersede_opposite_outcome(tag, out_dir, res_dir, usable=usable)
    result["superseded_usable_outputs"] = superseded
    if write_summary_json:
        write_run_outcome_files(
            tag,
            out_dir,
            res_dir,
            usable=usable,
            body=json.dumps(result, indent=2) + "\n",
        )
    print(
        f"  -> games={gsprt_sum['games']} W/L/D={gsprt_sum['wins']}/{gsprt_sum['losses']}/{gsprt_sum['draws']} "
        f"ptnml={gsprt_sum['ptnml']} elo={gsprt_sum['elo']} ci={gsprt_sum['elo_ci95']} "
        f"LLR={gsprt_sum['llr']} bounds={gsprt_sum['llr_bounds']} "
        f"decision={gsprt_sum['decision']} stop={gsprt_sum['stopped_reason']} "
        f"forfeits={post['time_forfeit_count']} demotions={post['l2_to_l1_demotion_count']} "
        f"exhausted={exhausted} structural={'PASS' if structural.passed else 'FAIL'} "
        f"usable={usable} ({elapsed:.1f}s)",
        flush=True,
    )
    if abort_on_structural_fail and not structural.passed:
        raise RuntimeError(
            "structural FAIL (budget_exhausted / seldepth / missing telemetry / "
            f"info string error / hash / replay): {structural.failures}"
        )
    if not post["ok"]:
        raise RuntimeError(
            f"A1-rev1 post-run validator FAILED ({post['invalid_reason']}): "
            f"time_forfeits={post['time_forfeit_count']} "
            f"openings={post['time_forfeit_opening_indices']} "
            f"l2_to_l1_demotions={post['l2_to_l1_demotion_count']}. "
            "Rerun from opening 1 with nodes-only (no tc)."
        )
    return result
