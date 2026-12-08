"""Harness configuration: GSPRT defaults, anchors/controls, paths, seeds."""

from __future__ import annotations

import pathlib
from dataclasses import dataclass, field
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[3]
BIN_DIR = ROOT / "tools" / "bench-bin"
RES_DIR = ROOT / "benchmarks" / "harness"
ART_DIR = RES_DIR / "artifacts"
LOCKFILE = ROOT / "tools" / "benchmark" / "hashes.lock.json"

NABLA = ROOT / "target" / "release" / "nabla"
BASELINES = ROOT / "tools" / "baselines" / "target" / "release" / "nabla-baselines"
FASTCHESS = BIN_DIR / "fastchess"
STOCKFISH = BIN_DIR / "stockfish"
LC0 = BIN_DIR / "lc0"
ORDO = BIN_DIR / "ordo"

BOOK_8MOVES = BIN_DIR / "8moves_v3.pgn"
BOOK_NOOB = BIN_DIR / "noob_3moves.epd"

# Default experiment seed (recorded in every run manifest).
BASE_SEED = 20261208

# Match protocol defaults.
THREADS = 1
HASH_MB = 16
CONCURRENCY = 1  # sequential for reproducible pair ordering / LLR logging
TC_SHORT = "2+0.02"
MAX_GAMES = 4000

# GSPRT defaults (user request).
GSPRT_DEFAULTS = {
    "elo0": 0.0,
    "elo1": 5.0,
    "alpha": 0.05,
    "beta": 0.05,
    "elo_model": "normalized",
}

# Fixed-node twin ladder for Nabla self-tests (generous enough for Level 2).
NABLA_FIXED_NODES = {
    0: 64,
    1: 512,
    2: 4096,
}

# ---------------------------------------------------------------------------
# Anchors / controls (config entries; not UCI_Elo wall-clock anchors)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EngineConfig:
    """Declarative engine entry for the harness."""

    name: str
    kind: str  # nabla | stockfish | maia | pesto | material | random
    options: dict[str, Any] = field(default_factory=dict)
    # Time control overrides; None → use experiment TC / nodes.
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
    return [
        EngineConfig(name=f"AB-PeSTO-{d}", kind="pesto", depth=d) for d in (0, 1, 2)
    ]


def maia_controls() -> list[EngineConfig]:
    """Maia 1-node controls; net SHA256 must match hashes.lock.json."""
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


def nabla_levels(telemetry: bool = True) -> list[EngineConfig]:
    return [
        EngineConfig(
            name=f"Nabla-L{lvl}",
            kind="nabla",
            options={
                "Level": lvl,
                "Temperature": 0,
                "Telemetry": "true" if telemetry else "false",
            },
        )
        for lvl in (0, 1, 2)
    ]


def all_anchor_controls() -> dict[str, list[EngineConfig]]:
    return {
        "sf_depth": stockfish_depth_ladder(),
        "sf_nodes": stockfish_nodes_ladder(),
        "pesto_depth": pesto_depth_ladder(),
        "maia_1node": maia_controls(),
        "nabla_levels": nabla_levels(),
    }


def engine_fastchess_args(
    cfg: EngineConfig,
    *,
    tc: str | None = None,
    nodes: int | None = None,
) -> list[str]:
    """Translate an EngineConfig into fastchess ``-engine`` argv fragments."""
    use_tc = cfg.tc if cfg.tc is not None else tc
    use_nodes = cfg.nodes if cfg.nodes is not None else nodes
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
        parts += [
            f"cmd={BASELINES}",
            f"args=--mode pesto --depth {d}",
            f"name={cfg.name}",
        ]
    elif cfg.kind == "material":
        parts += [f"cmd={BASELINES}", "args=--mode material", f"name={cfg.name}"]
    elif cfg.kind == "random":
        parts += [f"cmd={BASELINES}", "args=--mode random", f"name={cfg.name}"]
    else:
        raise ValueError(f"unknown engine kind: {cfg.kind}")

    for k, v in cfg.options.items():
        parts.append(f"option.{k}={v}")

    if cfg.kind == "stockfish" and "Threads" not in cfg.options:
        parts.append(f"option.Threads={THREADS}")
    if cfg.kind == "stockfish" and "Hash" not in cfg.options:
        parts.append(f"option.Hash={HASH_MB}")

    # Limit: depth / nodes take precedence over clock when set on the config
    # or the experiment. fastchess accepts per-engine nodes=/depth=/tc=.
    if cfg.depth is not None and cfg.kind == "stockfish":
        parts.append(f"depth={cfg.depth}")
    elif use_nodes is not None:
        parts.append(f"nodes={use_nodes}")
    elif use_tc is not None:
        parts.append(f"tc={use_tc}")
    else:
        parts.append(f"tc={TC_SHORT}")

    return parts
