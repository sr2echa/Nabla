"""N-D: one-time seeded shuffle of the opening book; confirmatory uses sequential."""

from __future__ import annotations

import hashlib
import pathlib
import random
import re
from typing import Any


def split_pgn_games(text: str) -> list[str]:
    parts = re.split(r'(?=\[Event ")', text)
    return [p for p in parts if p.strip()]


def shuffle_book(
    source: pathlib.Path,
    dest: pathlib.Path,
    seed: int,
) -> dict[str, Any]:
    games = split_pgn_games(source.read_text(encoding="utf-8", errors="replace"))
    rng = random.Random(seed)
    order = list(range(len(games)))
    rng.shuffle(order)
    shuffled = [games[i] for i in order]
    # Ensure each game block ends with a blank line separator.
    body = "\n\n".join(g.strip() + "\n" for g in shuffled)
    dest.write_text(body, encoding="utf-8")
    digest = hashlib.sha256(dest.read_bytes()).hexdigest()
    order_digest = hashlib.sha256(",".join(map(str, order)).encode()).hexdigest()
    meta = {
        "source": str(source),
        "dest": str(dest),
        "seed": seed,
        "n_openings": len(games),
        "book_sha256": digest,
        "order_sha256": order_digest,
        "order_head": order[:20],
    }
    dest.with_suffix(dest.suffix + ".meta.json").write_text(
        __import__("json").dumps(meta, indent=2) + "\n", encoding="utf-8"
    )
    return meta


def assert_confirmatory_order(order: str) -> None:
    if order != "sequential":
        raise RuntimeError(
            f"N-D: confirmatory runs require order=sequential, got {order!r}. "
            "Refuse order=random on confirmatory tests."
        )
