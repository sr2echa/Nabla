"""Book shuffle + slice bounds (A1 / audit v3.3 / A1-rev1).

Never edit shuffled files after creation; re-shuffle only by recreating from source.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import random
import re
from typing import Any

from .registration import (
    BOOK_8MOVES_N,
    BOOK_8MOVES_SHA256,
    BOOK_8MOVES_SHUFFLE_SEED,
    BOOK_NOOB_N,
    BOOK_NOOB_SHA256,
    BOOK_NOOB_SHUFFLE_SEED,
    H5_MAX_ROUNDS,
    SIGMA_ROUNDS,
    SIGMA_START,
)


def split_pgn_games(text: str) -> list[str]:
    parts = re.split(r'(?=\[Event ")', text)
    return [p for p in parts if p.strip()]


def split_epd_lines(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]


def write_pgn(games: list[str], dest: pathlib.Path) -> str:
    body = "\n\n".join(g.strip() + "\n" for g in games)
    dest.write_text(body, encoding="utf-8")
    return hashlib.sha256(dest.read_bytes()).hexdigest()


def write_epd(lines: list[str], dest: pathlib.Path) -> str:
    dest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return hashlib.sha256(dest.read_bytes()).hexdigest()


def _require_sha(path: pathlib.Path, expected: str) -> str:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != expected:
        raise RuntimeError(f"SHA256 mismatch for {path.name}: got {digest}, expected {expected}")
    return digest


def shuffle_pgn_book(
    source: pathlib.Path,
    dest: pathlib.Path,
    seed: int,
    *,
    expected_n: int,
    expected_sha256: str,
) -> dict[str, Any]:
    if dest.exists():
        # Never silently edit an existing shuffle — refuse overwrite unless identical policy:
        # caller must delete deliberately. We error to protect committed order.
        raise RuntimeError(
            f"shuffled file already exists: {dest}. Delete it explicitly to re-shuffle "
            "(never edit in place)."
        )
    _require_sha(source, expected_sha256)
    games = split_pgn_games(source.read_text(encoding="utf-8", errors="replace"))
    if len(games) != expected_n:
        raise RuntimeError(f"{source.name}: expected {expected_n} openings, got {len(games)}")
    rng = random.Random(seed)
    order = list(range(len(games)))
    rng.shuffle(order)
    shuffled = [games[i] for i in order]
    digest = write_pgn(shuffled, dest)
    order_digest = hashlib.sha256(",".join(map(str, order)).encode()).hexdigest()
    sigma = shuffled[SIGMA_START - 1 : SIGMA_START - 1 + SIGMA_ROUNDS]
    h5_pool = shuffled[:H5_MAX_ROUNDS]
    meta = {
        "kind": "pgn",
        "source": str(source),
        "source_sha256": expected_sha256,
        "dest": str(dest),
        "seed": seed,
        "n_openings": len(games),
        "book_sha256": digest,
        "order_sha256": order_digest,
        "order_head": order[:20],
        "fastchess_start_indexing": "1-based",
        "never_edit_shuffled_files": True,
        "partition": {
            "h5_pool_openings_1_to": H5_MAX_ROUNDS,
            "h5_pool_sha256": hashlib.sha256(
                ("\n\n".join(g.strip() + "\n" for g in h5_pool)).encode()
            ).hexdigest(),
            "sigma_start_1based": SIGMA_START,
            "sigma_rounds": SIGMA_ROUNDS,
            "sigma_tail_sha256": hashlib.sha256(
                ("\n\n".join(g.strip() + "\n" for g in sigma)).encode()
            ).hexdigest(),
        },
    }
    dest.with_suffix(dest.suffix + ".meta.json").write_text(
        json.dumps(meta, indent=2) + "\n", encoding="utf-8"
    )
    return meta


def shuffle_epd_book(
    source: pathlib.Path,
    dest: pathlib.Path,
    seed: int,
    *,
    expected_n: int,
    expected_sha256: str,
) -> dict[str, Any]:
    if dest.exists():
        raise RuntimeError(
            f"shuffled file already exists: {dest}. Delete it explicitly to re-shuffle "
            "(never edit in place)."
        )
    _require_sha(source, expected_sha256)
    lines = split_epd_lines(source.read_text(encoding="utf-8", errors="replace"))
    if len(lines) != expected_n:
        raise RuntimeError(f"{source.name}: expected {expected_n} positions, got {len(lines)}")
    rng = random.Random(seed)
    order = list(range(len(lines)))
    rng.shuffle(order)
    shuffled = [lines[i] for i in order]
    digest = write_epd(shuffled, dest)
    order_digest = hashlib.sha256(",".join(map(str, order)).encode()).hexdigest()
    meta = {
        "kind": "epd",
        "source": str(source),
        "source_sha256": expected_sha256,
        "dest": str(dest),
        "seed": seed,
        "n_openings": len(lines),
        "book_sha256": digest,
        "order_sha256": order_digest,
        "order_head": order[:20],
        "fastchess_start_indexing": "1-based",
        "never_edit_shuffled_files": True,
        "partition": {
            "ava_prime_start": 1,
            "ava_prime_rounds_max": 20_000,
            "exploratory_nelo_start": 20_001,
            "exploratory_nelo_rounds": 28_000,
        },
    }
    dest.with_suffix(dest.suffix + ".meta.json").write_text(
        json.dumps(meta, indent=2) + "\n", encoding="utf-8"
    )
    return meta


def shuffle_book(source: pathlib.Path, dest: pathlib.Path, seed: int) -> dict[str, Any]:
    """Back-compat entry for 8moves PGN shuffle."""
    return shuffle_pgn_book(
        source,
        dest,
        seed,
        expected_n=BOOK_8MOVES_N,
        expected_sha256=BOOK_8MOVES_SHA256,
    )


def assert_confirmatory_order(order: str) -> None:
    if order != "sequential":
        raise RuntimeError(
            f"N-D: confirmatory runs require order=sequential, got {order!r}. "
            "Refuse order=random on confirmatory tests."
        )


def assert_no_wrap(*, start_1based: int, rounds: int, slice_end: int) -> None:
    """Assert start + rounds - 1 <= slice_end (1-based, no wrap)."""
    if start_1based < 1:
        raise RuntimeError(
            f"start must be 1-based (>=1), got {start_1based} "
            "(fastchess v1.8.3 rejects start=0)"
        )
    last = start_1based + rounds - 1
    if last > slice_end:
        raise RuntimeError(
            f"no-wrap violated: start({start_1based}) + rounds({rounds}) - 1 "
            f"= {last} > slice_end({slice_end})"
        )


def assert_h5_rounds(rounds: int) -> None:
    if rounds > H5_MAX_ROUNDS:
        raise RuntimeError(
            f"H5 rounds N={rounds} > {H5_MAX_ROUNDS}: stop and report to Project Lead "
            "(openings 34201–34700 reserved for σ_pg)."
        )
    if rounds < 1:
        raise RuntimeError(f"H5 rounds must be >=1, got {rounds}")
