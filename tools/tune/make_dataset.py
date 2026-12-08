#!/usr/bin/env python3
"""Build the Stage-A Texel quiet-position dataset from one pinned Lichess month.

Streams a zstd-compressed Lichess open-database PGN (CC0), filters games, writes
candidate midgame positions, then invokes `nabla-tune --materialize-dataset` to
apply v0.1 `is_truly_quiet` once, dedupe by Zobrist, and split 90/5/5 by game.

The full train/val/test EPDs are written under tune/data/ but are gitignored;
only manifest.json and sample_20k.epd are committed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

import chess
import chess.pgn
import zstandard as zstd

# Pinned source (CC0). Verified 2026-12-08 against database.lichess.org.
# 2017-01 rapid/classical @ ≥2200 yields ≪1M quiet positions; 2020-01 is large
# enough that the blitz fallback can reach the target in one month.
SOURCE_URL = (
    "https://database.lichess.org/standard/lichess_db_standard_rated_2020-01.pgn.zst"
)
SOURCE_NAME = "lichess_db_standard_rated_2020-01.pgn.zst"
SEED = 20261208
TARGET_QUIET = 1_000_000
MAX_POS_PER_GAME = 8
MIN_PLY = 16
MIN_RATING = 2200
# Estimated duration: base + 40 * increment (seconds).
MIN_TC_SECONDS = 480  # rapid/classical
MIN_TC_BLITZ_FALLBACK = 180  # blitz inclusive fallback


def parse_tc(tc: str) -> tuple[int, int] | None:
    if not tc or tc == "-":
        return None
    tc = tc.strip()
    if "+" in tc:
        a, b = tc.split("+", 1)
    elif "|" in tc:
        a, b = tc.split("|", 1)
    else:
        a, b = tc, "0"
    try:
        return int(a), int(b)
    except ValueError:
        return None


def tc_seconds(tc: str) -> int | None:
    parsed = parse_tc(tc)
    if parsed is None:
        return None
    base, inc = parsed
    return base + 40 * inc


def game_result_white(game: chess.pgn.Game) -> float | None:
    res = game.headers.get("Result", "*")
    if res == "1-0":
        return 1.0
    if res == "0-1":
        return 0.0
    if res == "1/2-1/2":
        return 0.5
    return None


def rated_ok(game: chess.pgn.Game) -> bool:
    try:
        w = int(game.headers.get("WhiteElo", "0"))
        b = int(game.headers.get("BlackElo", "0"))
    except ValueError:
        return False
    return w >= MIN_RATING and b >= MIN_RATING


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            buf = f.read(chunk)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def open_source(path: Path | None):
    """Open local .zst if present and non-empty, else stream from SOURCE_URL."""
    if path is not None and path.exists() and path.stat().st_size > 1_000_000:
        print(f"reading local {path} ({path.stat().st_size} bytes)", flush=True)
        return path.open("rb"), path.stat().st_size, False
    print(f"streaming {SOURCE_URL}", flush=True)
    resp = urlopen(SOURCE_URL)
    cl = resp.headers.get("Content-Length")
    return resp, int(cl) if cl else None, True


def extract_candidates(
    source_fh,
    candidates_path: Path,
    *,
    include_blitz: bool,
    target_candidates: int,
    content_length: int | None,
    max_games: int | None = None,
) -> dict:
    """Stream PGN, write candidate lines: fen; result; game_id; ply."""
    min_tc = MIN_TC_BLITZ_FALLBACK if include_blitz else MIN_TC_SECONDS
    dctx = zstd.ZstdDecompressor()
    games_seen = 0
    games_kept = 0
    candidates = 0
    bytes_consumed = 0
    tc_mix = {"rapid_classical": 0, "blitz": 0}
    stopping = None

    import io

    candidates_path.parent.mkdir(parents=True, exist_ok=True)

    class CountingReader(io.RawIOBase):
        def __init__(self, fh):
            self.fh = fh

        def readable(self) -> bool:
            return True

        def read(self, n: int = -1):
            nonlocal bytes_consumed
            data = self.fh.read(n if n is not None and n >= 0 else -1)
            if data:
                bytes_consumed += len(data)
            return data

        def readinto(self, b):
            data = self.read(len(b))
            n = len(data)
            b[:n] = data
            return n

    hasher = hashlib.sha256()

    class HashingReader(CountingReader):
        def read(self, n: int = -1):
            data = super().read(n)
            if data:
                hasher.update(data)
            return data

    def headers_keep(headers: chess.pgn.Headers) -> bool:
        try:
            w = int(headers.get("WhiteElo", "0"))
            b = int(headers.get("BlackElo", "0"))
        except ValueError:
            return False
        if w < MIN_RATING or b < MIN_RATING:
            return False
        if headers.get("Result", "*") not in ("1-0", "0-1", "1/2-1/2"):
            return False
        secs = tc_seconds(headers.get("TimeControl", ""))
        if secs is None or secs < min_tc:
            return False
        if headers.get("Variant", "Standard") not in ("Standard", "Chess", ""):
            return False
        return True

    class SelectiveBuilder(chess.pgn.GameBuilder):
        def end_headers(self):
            # Skip movetext parsing for games that fail the header filters.
            # read_game still returns the (move-less) Game; we re-check headers.
            if not headers_keep(self.game.headers):
                return chess.pgn.SKIP
            return None

    with dctx.stream_reader(HashingReader(source_fh)) as reader:
        tfile = io.TextIOWrapper(reader, encoding="utf-8", errors="replace")
        with candidates_path.open("w", encoding="utf-8") as out:
            while True:
                game = chess.pgn.read_game(tfile, Visitor=SelectiveBuilder)
                if game is None:
                    stopping = (
                        f"end_of_file after {games_seen} games; "
                        f"compressed_bytes={bytes_consumed}"
                    )
                    break
                games_seen += 1
                if games_seen % 200000 == 0:
                    print(
                        f"  scanned {games_seen} games, kept {games_kept}, "
                        f"candidates {candidates}",
                        flush=True,
                    )
                if max_games is not None and games_seen >= max_games:
                    stopping = (
                        f"max_games={max_games} after candidates={candidates}; "
                        f"compressed_bytes={bytes_consumed}"
                    )
                    break
                if not headers_keep(game.headers):
                    continue

                result = game_result_white(game)
                if result is None:
                    continue
                secs = tc_seconds(game.headers.get("TimeControl", "")) or 0
                if secs >= MIN_TC_SECONDS:
                    tc_mix["rapid_classical"] += 1
                else:
                    tc_mix["blitz"] += 1

                games_kept += 1
                game_id = game.headers.get("Site", f"game-{games_seen}")
                board = game.board()
                ply = 0
                eligible: list[tuple[str, int]] = []
                for move in game.mainline_moves():
                    board.push(move)
                    ply += 1
                    if ply < MIN_PLY:
                        continue
                    if board.is_check():
                        continue
                    eligible.append((board.fen(), ply))

                if not eligible:
                    continue
                if len(eligible) > MAX_POS_PER_GAME:
                    idxs = [
                        int(round(i * (len(eligible) - 1) / (MAX_POS_PER_GAME - 1)))
                        for i in range(MAX_POS_PER_GAME)
                    ]
                    seen_i: set[int] = set()
                    picks = []
                    for i in idxs:
                        if i not in seen_i:
                            seen_i.add(i)
                            picks.append(eligible[i])
                else:
                    picks = list(eligible)

                for fen, p in picks[:MAX_POS_PER_GAME]:
                    out.write(f"{fen}; {result}; {game_id}; {p}\n")
                    candidates += 1

                if candidates >= target_candidates:
                    stopping = (
                        f"candidate_cap candidates>={target_candidates} "
                        f"after {games_seen} games; compressed_bytes={bytes_consumed}"
                    )
                    break

    return {
        "games_seen": games_seen,
        "games_kept": games_kept,
        "candidates": candidates,
        "tc_mix_games": tc_mix,
        "include_blitz": include_blitz,
        "min_tc_seconds": min_tc,
        "stopping_rule": stopping
        or f"completed_scan games={games_seen} compressed_bytes={bytes_consumed}",
        "compressed_bytes_consumed": bytes_consumed,
        "content_length": content_length,
        "source_sha256_of_consumed_compressed_bytes": hasher.hexdigest(),
        "candidates_path": str(candidates_path),
    }


def materialize(nabla_tune: Path, candidates: Path, out_dir: Path) -> dict:
    cmd = [
        str(nabla_tune),
        "--materialize-dataset",
        "--candidates",
        str(candidates),
        "--out-dir",
        str(out_dir),
        "--seed",
        str(SEED),
        "--target-quiet",
        str(TARGET_QUIET),
        "--sample-size",
        "20000",
    ]
    print("running:", " ".join(cmd), flush=True)
    subprocess.check_call(cmd)
    manifest_path = out_dir / "manifest_partial.json"
    with manifest_path.open() as f:
        return json.load(f)


def write_sample(train_epd: Path, sample_path: Path, n: int = 20000) -> str:
    rng = random.Random(SEED)
    lines = []
    with train_epd.open() as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                lines.append(line)
    if len(lines) > n:
        lines = rng.sample(lines, n)
    else:
        lines = lines[:n]
    sample_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return sha256_file(sample_path)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--source",
        type=Path,
        default=Path("/tmp/lichess") / SOURCE_NAME,
        help="local path to the pinned .pgn.zst",
    )
    ap.add_argument(
        "--out-dir",
        type=Path,
        default=Path("tune/data"),
    )
    ap.add_argument(
        "--nabla-tune",
        type=Path,
        default=Path("target/release/nabla-tune"),
    )
    ap.add_argument(
        "--force-blitz",
        action="store_true",
        help="include blitz (estimated duration >= 180s) from the start",
    )
    args = ap.parse_args()

    if not args.nabla_tune.exists():
        print(
            f"error: {args.nabla_tune} not found; build with cargo build --release -p nabla-tune",
            file=sys.stderr,
        )
        return 1

    args.out_dir.mkdir(parents=True, exist_ok=True)
    candidates = args.out_dir / "candidates.raw.epd"
    content_length = None
    streamed = True
    include_blitz = bool(args.force_blitz)
    extract_meta: dict

    if not include_blitz:
        fh, content_length, streamed = open_source(args.source)
        try:
            print("=== pass 1: rapid/classical only (max 400k games probe) ===", flush=True)
            extract_meta = extract_candidates(
                fh,
                candidates,
                include_blitz=False,
                target_candidates=int(2.4 * TARGET_QUIET),
                content_length=content_length,
                max_games=400_000,
            )
        finally:
            fh.close()
        print(json.dumps(extract_meta, indent=2), flush=True)
        # Extrapolate: if probe yield cannot reach ~1M quiet, fall back.
        games = max(1, extract_meta["games_seen"])
        cand = extract_meta["candidates"]
        if cand < 200_000:
            print(
                f"RC probe candidates={cand} after {games} games; "
                f"falling back to blitz-inclusive mix",
                flush=True,
            )
            include_blitz = True
        else:
            # Continue RC-only to target on a fresh stream.
            fh, content_length, streamed = open_source(args.source)
            try:
                extract_meta = extract_candidates(
                    fh,
                    candidates,
                    include_blitz=False,
                    target_candidates=int(2.4 * TARGET_QUIET),
                    content_length=content_length,
                )
            finally:
                fh.close()

    if include_blitz:
        fh, content_length, streamed = open_source(args.source)
        try:
            print(
                f"=== blitz-inclusive extract (base+40*inc >= {MIN_TC_BLITZ_FALLBACK}s) ===",
                flush=True,
            )
            extract_meta = extract_candidates(
                fh,
                candidates,
                include_blitz=True,
                target_candidates=int(2.4 * TARGET_QUIET),
                content_length=content_length,
            )
        finally:
            fh.close()
        print(json.dumps(extract_meta, indent=2), flush=True)

    partial = materialize(args.nabla_tune, candidates, args.out_dir)

    sample_path = args.out_dir / "sample_20k.epd"
    train_path = args.out_dir / "train.epd"
    sample_sha = write_sample(train_path, sample_path, 20000)

    files = {
        "train.epd": sha256_file(train_path) if train_path.exists() else None,
        "val.epd": sha256_file(args.out_dir / "val.epd"),
        "test.epd": sha256_file(args.out_dir / "test.epd"),
        "sample_20k.epd": sample_sha,
    }

    source_sha = extract_meta.get("source_sha256_of_consumed_compressed_bytes")
    full_local = (
        args.source.exists()
        and content_length is not None
        and args.source.stat().st_size == content_length
    )
    if full_local:
        source_sha = sha256_file(args.source)

    manifest = {
        "version": "texel-v1",
        "seed": SEED,
        "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": {
            "url": SOURCE_URL,
            "name": SOURCE_NAME,
            "license": "CC0",
            "sha256": source_sha,
            "sha256_scope": "full file" if full_local else "consumed compressed prefix (stream stop)",
            "content_length": content_length,
            "bytes_consumed": extract_meta.get("compressed_bytes_consumed"),
            "publisher": "database.lichess.org",
            "verified": "2026-12-08",
            "streamed": streamed,
        },
        "filters": {
            "rated_standard": True,
            "min_rating_both": MIN_RATING,
            "time_control": {
                "estimate": "base + 40 * increment",
                "rapid_classical_min_seconds": MIN_TC_SECONDS,
                "include_blitz": include_blitz,
                "blitz_min_seconds_if_included": MIN_TC_BLITZ_FALLBACK,
            },
            "min_ply": MIN_PLY,
            "skip_in_check": True,
            "is_truly_quiet": "L1 static == qsearch (|dE|<1e-4) with Params::default v0.1; frozen in EPD",
            "max_positions_per_game": MAX_POS_PER_GAME,
            "dedupe": "zobrist global, then drop later-split collisions (train < val < test)",
            "split": "by game 90/5/5, seed 20261208",
            "label": "game result White POV {1, 0.5, 0}",
        },
        "extract": extract_meta,
        "materialize": partial,
        "output_sha256": files,
        "tc_mix_note": (
            "rapid/classical only"
            if not include_blitz
            else "FALLBACK: rapid/classical + blitz (base+40*inc >= 180s)"
        ),
    }

    # Fold quiet/split stats to top-level for the report.
    for k in ("counts", "wdl", "phi_buckets", "stopping_rule_quiet"):
        if k in partial:
            manifest[k] = partial[k]

    man_path = args.out_dir / "manifest.json"
    man_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {man_path}", flush=True)
    print(f"wrote {sample_path} ({files['sample_20k.epd']})", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
