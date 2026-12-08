"""Pre-game bestmove divergence check for A′ and σ."""

from __future__ import annotations

import hashlib
import pathlib
import re
import subprocess
from typing import Any, Sequence

from .a2_allowlist import (
    A2_GATE_ROLE,
    A2_POS_LIST_SHA256,
    A2_POS_N,
    A2_POS_START_1BASED,
)
from .config import BOOK_NOOB_SHUF, NABLA, PRIMARY_NODES, ROOT
from .registration import (
    AVA_PRIME_MAX_ROUNDS,
    EXPLORATORY_NELO_ROUNDS,
    EXPLORATORY_NELO_START,
)

_BESTMOVE_RE = re.compile(r"^bestmove\s+(\S+)", re.M)

# noob_3moves.epd.shuf: A′ uses 1..20000, exploratory 20001..48000.
# Positions from 48001 onward are outside every registered audit slice.
OUTSIDE_SLICE_BOOK = BOOK_NOOB_SHUF
OUTSIDE_SLICE_START_1BASED = EXPLORATORY_NELO_START + EXPLORATORY_NELO_ROUNDS  # 48001
DEFAULT_MOVE_DIFF_SAMPLE = 500  # σ record-only sample size


def load_outside_slice_fens(
    *,
    book: pathlib.Path | None = None,
    start_1based: int = OUTSIDE_SLICE_START_1BASED,
    n: int = DEFAULT_MOVE_DIFF_SAMPLE,
) -> list[str]:
    path = pathlib.Path(book) if book else OUTSIDE_SLICE_BOOK
    if not path.is_file():
        raise RuntimeError(f"outside-slice book missing: {path}")
    lines = [
        ln.strip()
        for ln in path.read_text(encoding="utf-8", errors="replace").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    start0 = start_1based - 1
    if start0 < 0 or start0 + n > len(lines):
        raise RuntimeError(
            f"need {n} positions from 1-based {start_1based} in {path.name} "
            f"(book has {len(lines)}; outside-slice start must clear A′ "
            f"1..{AVA_PRIME_MAX_ROUNDS} and exploratory "
            f"{EXPLORATORY_NELO_START}..{OUTSIDE_SLICE_START_1BASED - 1})"
        )
    return lines[start0 : start0 + n]


def load_a2_precheck_fens(
    *,
    book: pathlib.Path | None = None,
) -> tuple[list[str], str]:
    """Load the Amendment A2 1,500-position pre-check set and verify list SHA."""
    fens = load_outside_slice_fens(
        book=book,
        start_1based=A2_POS_START_1BASED,
        n=A2_POS_N,
    )
    digest = hashlib.sha256(("\n".join(fens) + "\n").encode()).hexdigest()
    if digest != A2_POS_LIST_SHA256:
        raise RuntimeError(
            f"A2 pre-check position-list SHA mismatch: got {digest}, "
            f"expected {A2_POS_LIST_SHA256}"
        )
    return fens, digest


def _bestmoves_for_options(
    fens: Sequence[str],
    *,
    level: int,
    extra_options: dict[str, Any] | None,
    nabla_bin: pathlib.Path | None = None,
    nodes: int = PRIMARY_NODES,
) -> list[str]:
    binary = pathlib.Path(nabla_bin) if nabla_bin else NABLA
    if not binary.is_file():
        raise RuntimeError(f"nabla binary missing: {binary}")
    cmds = [
        "uci",
        f"setoption name Level value {int(level)}",
        "setoption name Temperature value 0",
        "setoption name Telemetry value false",
    ]
    if extra_options:
        for k, v in extra_options.items():
            cmds.append(f"setoption name {k} value {v}")
    cmds.append("isready")
    for fen in fens:
        cmds += [f"position fen {fen}", f"go nodes {int(nodes)}"]
    cmds.append("quit")
    proc = subprocess.run(
        [str(binary)],
        input="\n".join(cmds) + "\n",
        capture_output=True,
        text=True,
        timeout=max(60, 2 * len(fens)),
        check=False,
        cwd=str(ROOT),
    )
    moves = _BESTMOVE_RE.findall(proc.stdout or "")
    if len(moves) != len(fens):
        raise RuntimeError(
            f"bestmove count mismatch: got {len(moves)} want {len(fens)}; "
            f"stderr={(proc.stderr or '')[:400]!r}"
        )
    return moves


def measure_move_diff_frac(
    *,
    level: int,
    options_a: dict[str, Any] | None,
    options_b: dict[str, Any] | None,
    min_frac: float | None = None,
    sample_n: int = DEFAULT_MOVE_DIFF_SAMPLE,
    nabla_bin: pathlib.Path | None = None,
    book: pathlib.Path | None = None,
    start_1based: int = OUTSIDE_SLICE_START_1BASED,
    nodes: int = PRIMARY_NODES,
    gate: bool = True,
    use_a2_precheck_set: bool = False,
) -> dict[str, Any]:
    """Compare bestmoves on outside-slice positions.

    When ``gate`` is True (A′), ``min_frac`` is required and a shortfall refuses
    the run. When ``gate`` is False (σ, PL 10:26), record only — never refuse.

    A′ (rev1 M1) must pass ``use_a2_precheck_set=True`` so the gate runs on the
    same 1,500 Amendment A2 positions (48,001–49,500).
    """
    pos_list_sha: str | None = None
    if use_a2_precheck_set:
        fens, pos_list_sha = load_a2_precheck_fens(book=book)
        sample_n = len(fens)
        start_1based = A2_POS_START_1BASED
    else:
        if sample_n < 500:
            raise RuntimeError(f"move-diff sample must be ≥500, got {sample_n}")
        fens = load_outside_slice_fens(
            book=book, start_1based=start_1based, n=sample_n
        )
    if gate:
        if min_frac is None:
            raise RuntimeError("--min-move-diff-frac is required when gating (A′)")
        if not (0.0 <= float(min_frac) <= 1.0):
            raise RuntimeError(f"--min-move-diff-frac must be in [0,1], got {min_frac}")
    moves_a = _bestmoves_for_options(
        fens, level=level, extra_options=options_a, nabla_bin=nabla_bin, nodes=nodes
    )
    moves_b = _bestmoves_for_options(
        fens, level=level, extra_options=options_b, nabla_bin=nabla_bin, nodes=nodes
    )
    n_diff = sum(1 for a, b in zip(moves_a, moves_b) if a != b)
    frac = n_diff / float(sample_n)
    thr = None if min_frac is None else float(min_frac)
    report: dict[str, Any] = {
        "move_diff_frac": frac,
        "move_diff_n": n_diff,
        "move_diff_sample_n": sample_n,
        "move_diff_min_frac": thr,
        "move_diff_gated": bool(gate),
        "move_diff_level": int(level),
        "move_diff_temperature": 0,
        "move_diff_book": str(
            (book or OUTSIDE_SLICE_BOOK).relative_to(ROOT)
            if (book or OUTSIDE_SLICE_BOOK).is_relative_to(ROOT)
            else (book or OUTSIDE_SLICE_BOOK)
        ),
        "move_diff_start_1based": int(start_1based),
        "move_diff_nodes": int(nodes),
        "move_diff_passed": (True if not gate else frac >= float(min_frac)),
        "move_diff_note": (
            "Pre-game check on positions outside every audit slice "
            f"(noob.shuf ≥{OUTSIDE_SLICE_START_1BASED}); not a measurement. "
            + (
                "A′: gated on --min-move-diff-frac."
                if gate
                else "σ: record-only (PL 10:26); no refuse."
            )
        ),
    }
    if use_a2_precheck_set:
        report["gate_role"] = A2_GATE_ROLE
        report["move_diff_position_list_sha256"] = pos_list_sha
        report["move_diff_end_1based"] = A2_POS_START_1BASED + sample_n - 1
        report["move_diff_note"] = (
            f"{A2_GATE_ROLE} Positions {A2_POS_START_1BASED}–"
            f"{A2_POS_START_1BASED + sample_n - 1}; list SHA {pos_list_sha}."
        )
    if gate and not report["move_diff_passed"]:
        raise RuntimeError(
            f"move-diff pre-check refused: frac={frac:.6f} < "
            f"min_move_diff_frac={float(min_frac)} "
            f"(diffs={n_diff}/{sample_n} at Level={level} T=0)"
        )
    return report
