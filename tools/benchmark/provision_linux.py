#!/usr/bin/env python3
"""Linux provisioner for Nabla benchmark binaries (pinned versions + SHA256).

Downloads / builds:
  - Stockfish 19
  - fastchess 1.8.3
  - Ordo 1.0 (built from source — upstream ships Windows .exe only)
  - lc0 0.32.1 (CPU / OpenBLAS or Eigen release)
  - Maia nets 1100 / 1500 / 1900
  - Opening books + EPD suites

Writes / verifies ``tools/benchmark/hashes.lock.json``.

Usage:
  python3 tools/benchmark/provision_linux.py
  python3 tools/benchmark/provision_linux.py --verify-only
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEST = ROOT / "tools" / "bench-bin"
LOCK = ROOT / "tools" / "benchmark" / "hashes.lock.json"

# Pinned download URLs. Hashes are filled into the lockfile on first successful
# fetch; subsequent runs require an exact match.
ARTIFACTS = {
    "stockfish_archive": {
        "url": "https://github.com/official-stockfish/Stockfish/releases/download/sf_19/stockfish-linux-x86-64-universal.tar.gz",
        "path": DEST / "_cache" / "stockfish-linux-x86-64-universal.tar.gz",
    },
    # Upstream's 1.8.3 release is tagged v1.8.3-alpha (no non-alpha Linux zip).
    "fastchess_archive": {
        "url": "https://github.com/Disservin/fastchess/releases/download/v1.8.3-alpha/fastchess-linux-x86-64.tar",
        "path": DEST / "_cache" / "fastchess-linux-x86-64.tar",
    },
    # v0.32.1 ships Windows/Android wheels only; we build the tagged source (Eigen).
    "lc0_source": {
        "url": "https://github.com/LeelaChessZero/lc0/archive/refs/tags/v0.32.1.tar.gz",
        "path": DEST / "_cache" / "lc0-v0.32.1.tar.gz",
    },
    "ordo_binary": {
        "url": "https://github.com/michiguel/Ordo/releases/download/1.0/ordo-linux64",
        "path": DEST / "_cache" / "ordo-linux64",
    },
    "ordo_source": {
        "url": "https://github.com/michiguel/Ordo/archive/refs/tags/1.0.tar.gz",
        "path": DEST / "_cache" / "ordo-1.0.tar.gz",
    },
    "8moves": {
        "url": "https://raw.githubusercontent.com/official-stockfish/books/master/8moves_v3.pgn.zip",
        "path": DEST / "_cache" / "8moves_v3.pgn.zip",
    },
    "noob": {
        "url": "https://raw.githubusercontent.com/official-stockfish/books/master/noob_3moves.epd.zip",
        "path": DEST / "_cache" / "noob_3moves.epd.zip",
    },
    "maia-1100.pb.gz": {
        "url": "https://raw.githubusercontent.com/CSSLab/maia-chess/master/maia_weights/maia-1100.pb.gz",
        "path": DEST / "maia-1100.pb.gz",
    },
    "maia-1500.pb.gz": {
        "url": "https://raw.githubusercontent.com/CSSLab/maia-chess/master/maia_weights/maia-1500.pb.gz",
        "path": DEST / "maia-1500.pb.gz",
    },
    "maia-1900.pb.gz": {
        "url": "https://raw.githubusercontent.com/CSSLab/maia-chess/master/maia_weights/maia-1900.pb.gz",
        "path": DEST / "maia-1900.pb.gz",
    },
    "wacnew.epd": {
        "url": "https://raw.githubusercontent.com/jdart1/arasan-chess/master/tests/wacnew.epd",
        "path": DEST / "wacnew.epd",
    },
    "bk.epd": {
        "url": "https://raw.githubusercontent.com/ChrisWhittington/Chess-EPDs/master/bratko-kopec.epd",
        "path": DEST / "bk.epd",
    },
}

# Final installed binary / data paths whose hashes are locked.
INSTALLED = {
    "stockfish": DEST / "stockfish",
    "fastchess": DEST / "fastchess",
    "lc0": DEST / "lc0",
    "ordo": DEST / "ordo",
    "8moves_v3.pgn": DEST / "8moves_v3.pgn",
    "noob_3moves.epd": DEST / "noob_3moves.epd",
    "maia-1100.pb.gz": DEST / "maia-1100.pb.gz",
    "maia-1500.pb.gz": DEST / "maia-1500.pb.gz",
    "maia-1900.pb.gz": DEST / "maia-1900.pb.gz",
    "wacnew.epd": DEST / "wacnew.epd",
    "bk.epd": DEST / "bk.epd",
}

VERSIONS = {
    "stockfish": "19 (sf_19 / linux-x86-64-universal)",
    "fastchess": "1.8.3-alpha (upstream tag for 1.8.3)",
    "ordo": "1.0 (ordo-linux64 release asset)",
    "lc0": "0.32.1 (built from tagged source, Eigen backend)",
    "maia_nets": "CSSLab/maia-chess master weights (1100/1500/1900)",
}


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_lock() -> dict:
    if LOCK.exists():
        return json.loads(LOCK.read_text(encoding="utf-8"))
    return {"versions": VERSIONS, "sha256": {}}


def save_lock(lock: dict) -> None:
    lock["versions"] = VERSIONS
    LOCK.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"[lock] wrote {LOCK.relative_to(ROOT)}")


def download(url: str, target: pathlib.Path, fallbacks: list[str] | None = None) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and target.stat().st_size > 0:
        print(f"cached  {target.name} ({target.stat().st_size:,} B)")
        return
    urls = [url] + list(fallbacks or [])
    last_err: Exception | None = None
    for u in urls:
        print(f"fetch   {target.name} <- {u}")
        tmp = target.with_suffix(target.suffix + ".part")
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "NablaBench/1.0"})
            with urllib.request.urlopen(req, timeout=180) as resp, tmp.open("wb") as fh:
                shutil.copyfileobj(resp, fh)
            tmp.replace(target)
            return
        except Exception as exc:  # noqa: BLE001 — try next mirror
            last_err = exc
            print(f"  ! {exc}")
            tmp.unlink(missing_ok=True)
    raise RuntimeError(f"failed to download {target.name}: {last_err}")


def extract_zip(archive: pathlib.Path, dest: pathlib.Path) -> pathlib.Path:
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zf:
        zf.extractall(dest)
    return dest


def find_executable(root: pathlib.Path, names: list[str]) -> pathlib.Path:
    for name in names:
        for p in root.rglob(name):
            if p.is_file():
                return p
    raise FileNotFoundError(f"none of {names} under {root}")


def _extract_archive(archive: pathlib.Path, dest: pathlib.Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    name = archive.name
    if name.endswith(".zip"):
        extract_zip(archive, dest)
    else:
        subprocess.run(["tar", "xf", str(archive), "-C", str(dest)], check=True)


def install_stockfish(lock: dict) -> None:
    meta = ARTIFACTS["stockfish_archive"]
    download(meta["url"], meta["path"])
    with tempfile.TemporaryDirectory() as td:
        td_path = pathlib.Path(td)
        _extract_archive(meta["path"], td_path)
        exe = find_executable(
            td_path,
            ["stockfish", "stockfish-ubuntu-x86-64", "stockfish-linux-x86-64-universal"],
        )
        dest = INSTALLED["stockfish"]
        shutil.copy2(exe, dest)
        dest.chmod(dest.stat().st_mode | 0o111)
    _record(lock, "stockfish", dest)


def install_fastchess(lock: dict) -> None:
    meta = ARTIFACTS["fastchess_archive"]
    download(meta["url"], meta["path"], meta.get("fallback_urls"))
    with tempfile.TemporaryDirectory() as td:
        td_path = pathlib.Path(td)
        _extract_archive(meta["path"], td_path)
        exe = find_executable(td_path, ["fastchess"])
        dest = INSTALLED["fastchess"]
        shutil.copy2(exe, dest)
        dest.chmod(dest.stat().st_mode | 0o111)
    try:
        ver = subprocess.run(
            [str(dest), "--version"], capture_output=True, text=True, check=False
        )
        print(f"  fastchess: {(ver.stdout or ver.stderr).strip()[:120]}")
    except OSError as exc:
        print(f"  warning: could not exec fastchess: {exc}")
    _record(lock, "fastchess", dest)


def install_lc0(lock: dict) -> None:
    """Build lc0 v0.32.1 from the tagged git commit (no Linux binary on that release)."""
    subprocess.run(["pip3", "install", "--user", "meson", "ninja"], check=False)
    env = {
        **os.environ,
        "PATH": os.environ.get("PATH", "")
        + os.pathsep
        + str(pathlib.Path.home() / ".local" / "bin"),
    }
    src_root = DEST / "_cache" / "lc0-src"
    if not (src_root / ".git").exists():
        if src_root.exists():
            shutil.rmtree(src_root)
        subprocess.run(
            [
                "git",
                "clone",
                "--branch",
                "v0.32.1",
                "--depth",
                "1",
                "--recurse-submodules",
                "https://github.com/LeelaChessZero/lc0.git",
                str(src_root),
            ],
            check=True,
        )
    else:
        subprocess.run(
            ["git", "submodule", "update", "--init", "--recursive"],
            cwd=src_root,
            check=True,
        )
    build_dir = src_root / "build"
    if build_dir.exists():
        shutil.rmtree(build_dir)
    subprocess.run(
        [
            "meson",
            "setup",
            "build",
            "--buildtype=release",
            "-Dblas=false",
            "-Dopencl=false",
            "-Dcudnn=false",
            "-Dplain_cuda=false",
        ],
        cwd=src_root,
        check=True,
        env=env,
    )
    subprocess.run(["meson", "compile", "-C", "build", "-j", str(os.cpu_count() or 2)], cwd=src_root, check=True, env=env)
    candidates = list((src_root / "build").rglob("lc0"))
    if not candidates:
        raise RuntimeError("lc0 binary not produced")
    dest = INSTALLED["lc0"]
    shutil.copy2(candidates[0], dest)
    dest.chmod(dest.stat().st_mode | 0o111)
    _record(lock, "lc0", dest)


def install_ordo(lock: dict) -> None:
    """Install Ordo 1.0 Linux binary; fall back to building from source."""
    dest = INSTALLED["ordo"]
    try:
        meta = ARTIFACTS["ordo_binary"]
        download(meta["url"], meta["path"])
        shutil.copy2(meta["path"], dest)
        dest.chmod(dest.stat().st_mode | 0o111)
    except Exception as exc:  # noqa: BLE001
        print(f"  ordo binary fetch failed ({exc}); building from source")
        meta = ARTIFACTS["ordo_source"]
        download(meta["url"], meta["path"])
        with tempfile.TemporaryDirectory() as td:
            td_path = pathlib.Path(td)
            subprocess.run(["tar", "xzf", str(meta["path"]), "-C", str(td_path)], check=True)
            src_root = next(td_path.glob("Ordo-*"))
            subprocess.run(
                ["make", "-C", str(src_root), "-j", str(os.cpu_count() or 2)], check=True
            )
            exe = find_executable(src_root, ["ordo"])
            shutil.copy2(exe, dest)
            dest.chmod(dest.stat().st_mode | 0o111)
    help_out = subprocess.run(
        [str(dest), "-h"], capture_output=True, text=True, check=False
    )
    (DEST / "ordo_help.txt").write_text(
        (help_out.stdout or "") + (help_out.stderr or ""), encoding="utf-8"
    )
    # Extract -M documentation into the investigation notes helper file.
    _record(lock, "ordo", dest)


def install_books(lock: dict) -> None:
    for key, out_name in (("8moves", "8moves_v3.pgn"), ("noob", "noob_3moves.epd")):
        meta = ARTIFACTS[key]
        download(meta["url"], meta["path"])
        with tempfile.TemporaryDirectory() as td:
            td_path = pathlib.Path(td)
            extract_zip(meta["path"], td_path)
            src = next(td_path.rglob(out_name))
            dest = INSTALLED[out_name]
            shutil.copy2(src, dest)
        _record(lock, out_name, dest)


def install_files(lock: dict) -> None:
    for name in (
        "maia-1100.pb.gz",
        "maia-1500.pb.gz",
        "maia-1900.pb.gz",
        "wacnew.epd",
        "bk.epd",
    ):
        meta = ARTIFACTS[name]
        download(meta["url"], meta["path"])
        _record(lock, name, INSTALLED[name])


def _record(lock: dict, key: str, path: pathlib.Path) -> None:
    digest = sha256_file(path)
    prev = lock.setdefault("sha256", {}).get(key)
    if prev and prev != digest:
        raise RuntimeError(
            f"SHA256 mismatch for {key}: lock has {prev}, got {digest} ({path})"
        )
    lock["sha256"][key] = digest
    print(f"  sha256 {key}: {digest}")


def verify_lock(lock: dict) -> None:
    missing = []
    bad = []
    for key, path in INSTALLED.items():
        if not path.exists():
            missing.append(key)
            continue
        digest = sha256_file(path)
        expected = lock.get("sha256", {}).get(key)
        if expected and expected != digest:
            bad.append((key, expected, digest))
        print(f"ok  {key}: {digest}")
    if missing or bad:
        raise SystemExit(f"verify failed: missing={missing} mismatched={bad}")
    print("all locked artifacts verified")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verify-only", action="store_true")
    args = ap.parse_args()
    DEST.mkdir(parents=True, exist_ok=True)
    (DEST / "_cache").mkdir(parents=True, exist_ok=True)
    lock = load_lock()
    if args.verify_only:
        verify_lock(lock)
        return
    install_stockfish(lock)
    install_fastchess(lock)
    install_ordo(lock)
    install_books(lock)
    install_files(lock)
    try:
        install_lc0(lock)
    except Exception as exc:  # noqa: BLE001
        print(f"WARNING: lc0 provision failed ({exc}). Maia controls unavailable.")
        lock.setdefault("notes", {})["lc0_error"] = str(exc)
    save_lock(lock)
    # Verify whatever we managed to install.
    present = {k: p for k, p in INSTALLED.items() if p.exists()}
    for key, path in present.items():
        digest = sha256_file(path)
        expected = lock.get("sha256", {}).get(key)
        if expected and expected != digest:
            raise SystemExit(f"SHA256 mismatch for {key}")
        print(f"ok  {key}: {digest}")
    missing = [k for k, p in INSTALLED.items() if not p.exists()]
    if missing:
        print(f"missing (optional or failed): {missing}")
    print(f"\nProvisioned under {DEST}")
    print("Pinned versions:", json.dumps(VERSIONS, indent=2))


if __name__ == "__main__":
    main()
