"""Harness configuration: primary track, anchors, paths (audit v3.3)."""

from __future__ import annotations

import hashlib
import json
import pathlib
import re
import subprocess
from dataclasses import dataclass, field
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[3]
BIN_DIR = ROOT / "tools" / "bench-bin"
RES_DIR = ROOT / "benchmarks" / "harness"
ART_DIR = RES_DIR / "artifacts"
# Live judging outputs (A′/σ/H5/exploratory). Gitignored — never rewrite tracked
# stand-ins under RES_DIR (N1: a tracked write dirties the tree for the next run).
RUN_DIR = RES_DIR / "runs"
LOCKFILE = ROOT / "tools" / "benchmark" / "hashes.lock.json"

NABLA = ROOT / "target" / "release" / "nabla"
BASELINES = ROOT / "tools" / "baselines" / "target" / "release" / "nabla-baselines"
FASTCHESS = BIN_DIR / "fastchess"
STOCKFISH = BIN_DIR / "stockfish"
LC0 = BIN_DIR / "lc0"
ORDO = BIN_DIR / "ordo"

BOOK_8MOVES = BIN_DIR / "8moves_v3.pgn"
BOOK_8MOVES_SHUF = BIN_DIR / "8moves_v3.pgn.shuf"
BOOK_NOOB = BIN_DIR / "noob_3moves.epd"
BOOK_NOOB_SHUF = BIN_DIR / "noob_3moves.epd.shuf"
SECOND_BOOK = BOOK_NOOB_SHUF

BASE_SEED = 20261208
BOOK_SHUFFLE_SEED = 20261208
THREADS = 1
HASH_MB = 16
CONCURRENCY = 2

# v3.3: nodes-only by default. tc is optional pending Project Lead clock ruling.
PRIMARY_TC: str | None = None
PRIMARY_NODES = 1_000_000_000
PRIMARY_TRACK = "primary_nodes"
CLOCK_ONLY_L2_NODE_CAP_AT_10_PLUS_0_1 = 27_160

AVA_PRIME_PARAM = "chi"
AVA_PRIME_BASE_MILLI = 350
AVA_PRIME_PERTURB_MILLI = 351

REQUIRED_FASTCHESS_VERSION = "1.8.3"
# Real fastchess --version line looks like:
#   fastchess alpha 1.8.3 compiled for ubuntu-22.04 20261107-d7b47e8 (CI)
# Capture the version token exactly; optional "alpha" label is allowed.
# Token must be exactly X.Y.Z then whitespace or end — reject 1.8.3.1 / 1.8.3-rc1.
_FASTCHESS_VERSION_RE = re.compile(
    r"^fastchess(?:\s+alpha)?\s+(?P<ver>\d+\.\d+\.\d+)(?=\s|$)",
    re.IGNORECASE,
)


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_hashes_lock() -> dict[str, Any]:
    return json.loads(LOCKFILE.read_text(encoding="utf-8"))


def expected_fastchess_sha256() -> str:
    return str(load_hashes_lock()["sha256"]["fastchess"])


def fastchess_version(bin_path: pathlib.Path | None = None) -> str:
    binary = pathlib.Path(bin_path) if bin_path else FASTCHESS
    try:
        p = subprocess.run(
            [str(binary), "--version"], capture_output=True, text=True, check=False
        )
        return (p.stdout or p.stderr).strip().splitlines()[0][:160]
    except OSError:
        return "unknown"


def parse_fastchess_version_token(version_line: str) -> str | None:
    """Return the exact ``X.Y.Z`` token from a fastchess --version line, or None."""
    m = _FASTCHESS_VERSION_RE.match(version_line.strip())
    return m.group("ver") if m else None


def require_fastchess_183(
    bin_path: pathlib.Path | None = None,
    *,
    allow_sha_mismatch: bool = False,
    expected_sha256: str | None = None,
) -> dict[str, Any]:
    """Refuse unless version token is exactly ``1.8.3`` and SHA matches lock.

    ``allow_sha_mismatch`` is a documented override for a different-platform
    build of the same 1.8.3 release (exploratory / A′ / smoke only — σ and H5
    must refuse the flag); the result records the override.
    """
    binary = pathlib.Path(bin_path) if bin_path else FASTCHESS
    if not binary.is_file():
        raise RuntimeError(f"fastchess binary missing: {binary}")
    ver_line = fastchess_version(binary)
    token = parse_fastchess_version_token(ver_line)
    if token != REQUIRED_FASTCHESS_VERSION:
        raise RuntimeError(
            f"fastchess version refused: line={ver_line!r} token={token!r}, "
            f"need exact {REQUIRED_FASTCHESS_VERSION}"
        )
    digest = sha256_file(binary)
    want = expected_sha256 if expected_sha256 is not None else expected_fastchess_sha256()
    sha_ok = digest == want
    if not sha_ok and not allow_sha_mismatch:
        raise RuntimeError(
            f"fastchess SHA256 mismatch: got {digest}, expected {want} "
            f"(from {LOCKFILE.name}). Pass allow_sha_mismatch only for a "
            "documented different-platform 1.8.3 build."
        )
    return {
        "fastchess_version": ver_line,
        "fastchess_version_token": token,
        "fastchess_sha256": digest,
        "fastchess_sha256_expected": want,
        "fastchess_sha256_ok": sha_ok,
        "fastchess_sha_mismatch_override": bool(allow_sha_mismatch) and not sha_ok,
        "fastchess_path": str(binary),
        "fastchess_required": REQUIRED_FASTCHESS_VERSION,
    }


@dataclass(frozen=True)
class EngineConfig:
    name: str
    kind: str
    options: dict[str, Any] = field(default_factory=dict)
    tc: str | None = None
    nodes: int | None = None
    depth: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def stockfish_depth_ladder() -> list[EngineConfig]:
    return [
        EngineConfig(
            name=f"SF-depth{d}",
            kind="stockfish",
            options={"Threads": THREADS, "Hash": HASH_MB},
            depth=d,
        )
        for d in (1, 2, 3)
    ]


def stockfish_nodes_ladder() -> list[EngineConfig]:
    return [
        EngineConfig(
            name=f"SF-nodes{n}",
            kind="stockfish",
            options={"Threads": THREADS, "Hash": HASH_MB},
            nodes=n,
        )
        for n in (64, 256, 1024, 4096)
    ]


def pesto_depth_ladder() -> list[EngineConfig]:
    return [EngineConfig(name=f"AB-PeSTO-{d}", kind="pesto", depth=d) for d in (0, 1, 2)]


def maia_controls() -> list[EngineConfig]:
    return [
        EngineConfig(
            name=f"Maia-{elo}",
            kind="maia",
            options={"Threads": 1},
            nodes=1,
            extra={"weights": f"maia-{elo}.pb.gz", "elo_label": elo},
        )
        for elo in (1100, 1500, 1900)
    ]


def nabla_engine(
    name: str,
    level: int,
    *,
    telemetry: bool = True,
    extra_options: dict[str, Any] | None = None,
) -> EngineConfig:
    opts: dict[str, Any] = {
        "Level": level,
        "Temperature": 0,
        "Telemetry": "true" if telemetry else "false",
    }
    if extra_options:
        opts.update(extra_options)
    return EngineConfig(name=name, kind="nabla", options=opts)


def all_anchor_controls() -> dict[str, list[EngineConfig]]:
    return {
        "sf_depth": stockfish_depth_ladder(),
        "sf_nodes": stockfish_nodes_ladder(),
        "pesto_depth": pesto_depth_ladder(),
        "maia_1node": maia_controls(),
    }


def engine_fastchess_args(
    cfg: EngineConfig,
    *,
    track: str = PRIMARY_TRACK,
    tc: str | None = None,
    nodes: int | None = None,
) -> list[str]:
    parts: list[str] = ["-engine"]
    if cfg.kind == "nabla":
        parts += [f"cmd={NABLA}", f"name={cfg.name}"]
    elif cfg.kind == "stockfish":
        parts += [f"cmd={STOCKFISH}", f"name={cfg.name}"]
    elif cfg.kind == "maia":
        weights = BIN_DIR / str(cfg.extra["weights"])
        parts += [f"cmd={LC0}", f"name={cfg.name}", f"option.WeightsFile={weights}"]
    elif cfg.kind == "pesto":
        d = cfg.depth if cfg.depth is not None else 2
        parts += [f"cmd={BASELINES}", f"args=--mode pesto --depth {d}", f"name={cfg.name}"]
    else:
        raise ValueError(cfg.kind)

    for k, v in cfg.options.items():
        parts.append(f"option.{k}={v}")

    if cfg.kind == "stockfish":
        if "Threads" not in cfg.options:
            parts.append(f"option.Threads={THREADS}")
        if "Hash" not in cfg.options:
            parts.append(f"option.Hash={HASH_MB}")

    if cfg.depth is not None and cfg.kind == "stockfish":
        parts.append(f"depth={cfg.depth}")
        return parts

    # Resolve nodes / optional tc. Engine-level overrides win.
    use_nodes = cfg.nodes if cfg.nodes is not None else nodes
    use_tc = cfg.tc if cfg.tc is not None else tc

    if track == PRIMARY_TRACK and cfg.kind == "nabla":
        parts.append(f"nodes={PRIMARY_NODES if use_nodes is None else use_nodes}")
        if use_tc:  # optional; omit by default (v3.3)
            parts.append(f"tc={use_tc}")
        return parts

    if use_nodes is not None:
        parts.append(f"nodes={use_nodes}")
    if use_tc:
        parts.append(f"tc={use_tc}")
    if use_nodes is None and not use_tc:
        raise ValueError(f"engine {cfg.name} needs nodes= or tc=")
    return parts
