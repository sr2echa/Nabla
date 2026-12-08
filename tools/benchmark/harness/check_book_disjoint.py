#!/usr/bin/env python3
"""A1.4: verify the second book is FEN-disjoint from 8moves_v3.

Compares normalized FENs (piece placement, side, castling, ep). For PGN books,
plays out each game's book moves from startpos (or [FEN]) with python-chess.

Regenerated output is written under the gitignored scratch dir with
repo-relative paths so a σ/H5 preflight never dirties tracked files.
"""

from __future__ import annotations

import json
import pathlib
import sys

import chess
import chess.pgn

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "benchmark"))

from harness.config import BOOK_8MOVES, BOOK_NOOB, RES_DIR, sha256_file  # noqa: E402
from harness.registration import BOOK_8MOVES_SHA256, BOOK_NOOB_SHA256  # noqa: E402

# Untracked (scratch/ is gitignored). Tracked book_disjoint_check.json is a
# committed reference only — never overwritten by regeneration.
OUT_PATH = RES_DIR / "scratch" / "book_disjoint_check.json"


def _rel(path: pathlib.Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT))
    except ValueError:
        return str(path)


def _norm_fen(board: chess.Board) -> str:
    return " ".join(board.fen().split()[:4])


def _norm_fen_str(fen: str) -> str:
    return " ".join(fen.strip().split()[:4])


def epd_positions(path: pathlib.Path) -> set[str]:
    out: set[str] = set()
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        out.add(_norm_fen_str(line))
    return out


def pgn_terminal_positions(path: pathlib.Path) -> set[str]:
    keys: set[str] = set()
    with path.open(encoding="utf-8", errors="replace") as fh:
        while True:
            game = chess.pgn.read_game(fh)
            if game is None:
                break
            board = game.board()
            node = game
            while node.variations:
                node = node.variation(0)
                board.push(node.move)
            keys.add(_norm_fen(board))
    return keys


def load_positions(path: pathlib.Path) -> set[str]:
    if path.suffix.lower() == ".epd":
        return epd_positions(path)
    return pgn_terminal_positions(path)


def check(
    primary: pathlib.Path = BOOK_8MOVES,
    second: pathlib.Path = BOOK_NOOB,
    *,
    out_path: pathlib.Path | None = None,
) -> dict:
    if not primary.exists() or not second.exists():
        raise FileNotFoundError(f"missing {primary} or {second}")
    p_sha, s_sha = sha256_file(primary), sha256_file(second)
    if primary.name.startswith("8moves") and p_sha != BOOK_8MOVES_SHA256:
        raise RuntimeError(f"8moves SHA256 mismatch: {p_sha}")
    if primary.name.startswith("noob") is False and second.name.startswith("noob"):
        if s_sha != BOOK_NOOB_SHA256:
            raise RuntimeError(f"noob SHA256 mismatch: {s_sha}")
    print(f"loading {primary.name}…", file=sys.stderr, flush=True)
    a = load_positions(primary)
    print(f"  {len(a)} positions", file=sys.stderr, flush=True)
    print(f"loading {second.name}…", file=sys.stderr, flush=True)
    b = load_positions(second)
    print(f"  {len(b)} positions", file=sys.stderr, flush=True)
    overlap = a & b
    report = {
        "primary": _rel(primary),
        "primary_sha256": p_sha,
        "primary_n": len(a),
        "second": _rel(second),
        "second_sha256": s_sha,
        "second_n": len(b),
        "overlap_n": len(overlap),
        "disjoint": len(overlap) == 0,
        "overlap_sample": sorted(overlap)[:10],
        "note": (
            "A1.4: A-vs-A′ and exploratory nElo use the second book; "
            "H5/σ_pg use the shuffled 8moves_v3 partition."
        ),
    }
    dest = out_path if out_path is not None else OUT_PATH
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> None:
    import argparse

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--primary", type=pathlib.Path, default=BOOK_8MOVES)
    p.add_argument("--second", type=pathlib.Path, default=BOOK_NOOB)
    p.add_argument(
        "--out",
        type=pathlib.Path,
        default=OUT_PATH,
        help="untracked output path (default: benchmarks/harness/scratch/...)",
    )
    args = p.parse_args()
    report = check(args.primary, args.second, out_path=args.out)
    print(json.dumps(report, indent=2))
    if not report["disjoint"]:
        raise SystemExit(
            f"A1.4 FAIL: {report['overlap_n']} overlapping FENs between "
            f"{args.primary.name} and {args.second.name}"
        )
    print("A1.4 PASS: FEN-disjoint", file=sys.stderr)


if __name__ == "__main__":
    main()
