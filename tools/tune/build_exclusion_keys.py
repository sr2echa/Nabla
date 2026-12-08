#!/usr/bin/env python3
"""Collect exclusion FENs for Stage A (plan §2).

Writes one FEN per line. `nabla-tune --materialize-dataset` hashes them with
Nabla's shakmaty Zobrist (`board::hash`), which differs from python-chess.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import chess
import chess.pgn

BENCH = [
    "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
    "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
    "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
    "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
    "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8",
    "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
    "r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4",
    "rnbqkb1r/pp2pppp/3p1n2/8/3NP3/8/PPP2PPP/RNBQKB1R w KQkq - 1 5",
    "2r3k1/pp3ppp/2n5/3p4/3P4/2N5/PP3PPP/2R3K1 w - - 0 1",
    "1k1r4/1pp4p/p7/4p3/8/P5P1/1PP4P/2K1R3 w - - 0 1",
    "1k1r3q/1ppn3p/p4b2/4p3/8/P2N2P1/1PP1R1BP/2K1Q3 w - - 0 1",
    "6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1",
    "8/8/8/4k3/8/8/4P3/4K3 w - - 0 1",
    "8/8/8/8/8/2k5/8/1K1Q4 w - - 0 1",
    "8/8/8/8/4k3/8/8/R3K3 w - - 0 1",
    "8/k7/3p4/p2P1p2/P2P1P2/8/8/K7 w - - 0 1",
]


def add_pgn(fens: set[str], path: Path) -> int:
    if not path.exists():
        return 0
    n = 0
    with path.open(encoding="utf-8", errors="replace") as f:
        while True:
            game = chess.pgn.read_game(f)
            if game is None:
                break
            board = game.board()
            fens.add(board.fen())
            n += 1
            for move in game.mainline_moves():
                board.push(move)
                fens.add(board.fen())
                n += 1
    return n


def add_epd(fens: set[str], path: Path) -> int:
    if not path.exists():
        return 0
    n = 0
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        # EPD: up to 4 fields, then ops (bm/id/;). Prefer first 4 tokens.
        fen_part = line.split(";")[0].strip()
        toks = fen_part.split()
        if len(toks) >= 4:
            fen_part = " ".join(toks[:4]) + " 0 1"
        elif fen_part.count(" ") < 5:
            fen_part = fen_part + " 0 1"
        try:
            board = chess.Board(fen_part)
            fens.add(board.fen())
            n += 1
        except ValueError:
            continue
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bench-bin", type=Path, default=Path("tools/bench-bin"))
    ap.add_argument("-o", type=Path, default=Path("tune/data/exclusion_fens.txt"))
    args = ap.parse_args()

    fens: set[str] = set(BENCH)
    counts = {
        "bench": len(BENCH),
        "8moves": add_pgn(fens, args.bench_bin / "8moves_v3.pgn"),
        "noob": add_epd(fens, args.bench_bin / "noob_3moves.epd"),
        "wac": add_epd(fens, args.bench_bin / "wacnew.epd"),
        "bk": add_epd(fens, args.bench_bin / "bk.epd"),
    }
    args.o.parent.mkdir(parents=True, exist_ok=True)
    args.o.write_text("\n".join(sorted(fens)) + "\n", encoding="utf-8")
    print({"unique_fens": len(fens), "sources": counts, "out": str(args.o)})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
