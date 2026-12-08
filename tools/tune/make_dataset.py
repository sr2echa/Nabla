#!/usr/bin/env python3
"""Build the Stage-A Texel quiet-position dataset (plan v2.1 §2).

Pinned Lichess open-database monthly .pgn.zst file(s) (CC0). Filters:
  rated standard; both ≥2200; rapid/classical (base+40*inc ≥ 480 s);
  Termination == Normal; ply ≥ 16; not in check; ≤8 pos/game;
  is_truly_quiet once with v0.1 (via nabla-tune --materialize-dataset).
Excludes Zobrist keys from books/suites/bench/Exp6/7 when exclusion keys are
provided. Global Zobrist dedupe before split; split by first game in file order
(seed 20261208); 90/5/5 train/val/test. Also writes a 1k root-decision suite
sampled from val-split games.

If rapid+classical cannot reach ~1.0M quiet positions within 3 pinned months,
blitz (base+40*inc ≥ 180 s) is added and manifest.tc_mix is set (headline).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import random
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

import chess
import chess.pgn
import zstandard as zstd

SEED = 20261208
TARGET_QUIET = 1_000_000
MAX_POS_PER_GAME = 8
MIN_PLY = 16
MIN_RATING = 2200
MIN_TC_RC = 480
MIN_TC_BLITZ = 180
MAX_MONTHS_BEFORE_BLITZ = 3

# Chronological pinned months (add more if yield is short).
PINNED_MONTHS = [
    "https://database.lichess.org/standard/lichess_db_standard_rated_2020-01.pgn.zst",
    "https://database.lichess.org/standard/lichess_db_standard_rated_2020-02.pgn.zst",
    "https://database.lichess.org/standard/lichess_db_standard_rated_2020-03.pgn.zst",
]


def parse_tc(tc: str) -> tuple[int, int] | None:
    if not tc or tc == "-":
        return None
    tc = tc.strip()
    if "+" in tc:
        a, b = tc.split("+", 1)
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


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            buf = f.read(chunk)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def download(url: str, dest: Path) -> dict:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 0:
        print(f"using cached {dest} ({dest.stat().st_size} bytes)", flush=True)
    else:
        print(f"downloading {url} -> {dest}", flush=True)
        with urlopen(url) as resp, dest.open("wb") as out:
            while True:
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                out.write(chunk)
    digest = sha256_file(dest)
    return {
        "url": url,
        "path": str(dest),
        "sha256": digest,
        "bytes": dest.stat().st_size,
        "name": dest.name,
        "license": "CC0",
        "publisher": "database.lichess.org",
        "verified": "2026-12-08",
    }


def headers_keep(headers: chess.pgn.Headers, min_tc: int) -> bool:
    try:
        w = int(headers.get("WhiteElo", "0"))
        b = int(headers.get("BlackElo", "0"))
    except ValueError:
        return False
    if w < MIN_RATING or b < MIN_RATING:
        return False
    if headers.get("Result", "*") not in ("1-0", "0-1", "1/2-1/2"):
        return False
    if headers.get("Termination", "Normal") != "Normal":
        return False
    if headers.get("Variant", "Standard") not in ("Standard", "Chess", ""):
        return False
    secs = tc_seconds(headers.get("TimeControl", ""))
    if secs is None or secs < min_tc:
        return False
    return True


def result_white(headers: chess.pgn.Headers) -> float | None:
    return {"1-0": 1.0, "0-1": 0.0, "1/2-1/2": 0.5}.get(headers.get("Result", "*"))


def extract_month(
    source: Path,
    out: io.TextIOBase,
    *,
    min_tc: int,
    target_candidates: int,
    candidates_so_far: int,
    month_index: int,
) -> dict:
    """Append candidate lines: fen; result; game_id; ply. Returns yield stats."""
    dctx = zstd.ZstdDecompressor()
    games_seen = 0
    games_kept = 0
    candidates = 0
    tc_mix = {"rapid_classical": 0, "blitz": 0}
    stopping = None

    class SelectiveBuilder(chess.pgn.GameBuilder):
        def end_headers(self):
            if not headers_keep(self.game.headers, min_tc):
                return chess.pgn.SKIP
            return None

    with source.open("rb") as raw, dctx.stream_reader(raw) as reader:
        tfile = io.TextIOWrapper(reader, encoding="utf-8", errors="replace")
        while True:
            game = chess.pgn.read_game(tfile, Visitor=SelectiveBuilder)
            if game is None:
                stopping = f"end_of_file games_seen={games_seen}"
                break
            games_seen += 1
            if games_seen % 200_000 == 0:
                print(
                    f"  [{source.name}] scanned {games_seen} kept {games_kept} "
                    f"cand+={candidates} total≈{candidates_so_far + candidates}",
                    flush=True,
                )
            if not headers_keep(game.headers, min_tc):
                continue
            result = result_white(game.headers)
            if result is None:
                continue
            secs = tc_seconds(game.headers.get("TimeControl", "")) or 0
            if secs >= MIN_TC_RC:
                tc_mix["rapid_classical"] += 1
            else:
                tc_mix["blitz"] += 1
            games_kept += 1
            # File-order game id: month index + Site/URL + local index.
            site = game.headers.get("Site", "")
            game_id = f"m{month_index}:{site or games_seen}"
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
                seen: set[int] = set()
                picks = []
                for i in idxs:
                    if i not in seen:
                        seen.add(i)
                        picks.append(eligible[i])
            else:
                picks = list(eligible)
            for fen, p in picks[:MAX_POS_PER_GAME]:
                out.write(f"{fen}; {result}; {game_id}; {p}\n")
                candidates += 1
            if candidates_so_far + candidates >= target_candidates:
                stopping = (
                    f"candidate_cap total>={target_candidates} "
                    f"after month_games={games_seen}"
                )
                break

    return {
        "games_seen": games_seen,
        "games_kept": games_kept,
        "candidates": candidates,
        "tc_mix_games": tc_mix,
        "stopping_rule": stopping or f"completed month games={games_seen}",
        "min_tc_seconds": min_tc,
    }


def materialize(nabla_tune: Path, candidates: Path, out_dir: Path) -> dict:
    exclusions = out_dir / "exclusion_fens.txt"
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
        "--suite-size",
        "1000",
    ]
    if exclusions.exists():
        cmd.extend(["--exclusions", str(exclusions)])
    # Root-decision suite from val-split games, not restricted to quiet (§2 F4).
    cmd.extend(["--suite-pool", str(candidates)])
    print("running:", " ".join(cmd), flush=True)
    subprocess.check_call(cmd)
    with (out_dir / "manifest_partial.json").open() as f:
        return json.load(f)


def write_sample(train_epd: Path, sample_path: Path, n: int = 20000) -> str:
    rng = random.Random(SEED)
    lines = [
        ln.strip()
        for ln in train_epd.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.startswith("#")
    ]
    if len(lines) > n:
        lines = rng.sample(lines, n)
    sample_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return sha256_file(sample_path)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache-dir", type=Path, default=Path("/tmp/lichess"))
    ap.add_argument("--out-dir", type=Path, default=Path("tune/data"))
    ap.add_argument(
        "--nabla-tune", type=Path, default=Path("target/release/nabla-tune")
    )
    ap.add_argument("--force-blitz", action="store_true")
    ap.add_argument(
        "--months",
        nargs="*",
        default=PINNED_MONTHS,
        help="pinned monthly .pgn.zst URLs in chronological order",
    )
    args = ap.parse_args()

    if not args.nabla_tune.exists():
        print(f"error: missing {args.nabla_tune}", file=sys.stderr)
        return 1

    args.out_dir.mkdir(parents=True, exist_ok=True)
    candidates_path = args.out_dir / "candidates.raw.epd"
    target_cand = int(2.4 * TARGET_QUIET)

    sources = []
    month_yields = []
    include_blitz = bool(args.force_blitz)
    min_tc = MIN_TC_BLITZ if include_blitz else MIN_TC_RC

    # Pass 1: rapid/classical across up to 3 months (or blitz if forced).
    with candidates_path.open("w", encoding="utf-8") as out:
        total = 0
        for i, url in enumerate(args.months[:MAX_MONTHS_BEFORE_BLITZ]):
            name = url.rsplit("/", 1)[-1]
            meta = download(url, args.cache_dir / name)
            sources.append(meta)
            print(
                f"=== extract {name} min_tc={min_tc} "
                f"(blitz={include_blitz}) ===",
                flush=True,
            )
            y = extract_month(
                Path(meta["path"]),
                out,
                min_tc=min_tc,
                target_candidates=target_cand,
                candidates_so_far=total,
                month_index=i,
            )
            y["source"] = meta["name"]
            month_yields.append(y)
            total += y["candidates"]
            print(json.dumps(y, indent=2), flush=True)
            if total >= target_cand:
                break

    partial = materialize(args.nabla_tune, candidates_path, args.out_dir)
    quiet = partial.get("counts", {}).get("all_quiet_deduped", 0)

    # Blitz fallback if RC across ≤3 months is short.
    if quiet < int(0.9 * TARGET_QUIET) and not include_blitz:
        print(
            f"HEADLINE: quiet={quiet} < 0.9M after ≤{MAX_MONTHS_BEFORE_BLITZ} "
            f"RC months; falling back to blitz (base+40*inc ≥ {MIN_TC_BLITZ}s)",
            flush=True,
        )
        include_blitz = True
        min_tc = MIN_TC_BLITZ
        with candidates_path.open("w", encoding="utf-8") as out:
            total = 0
            month_yields = []
            for i, url in enumerate(args.months):
                name = url.rsplit("/", 1)[-1]
                if not any(s["name"] == name for s in sources):
                    sources.append(download(url, args.cache_dir / name))
                meta = next(s for s in sources if s["name"] == name)
                print(f"=== blitz-inclusive extract {name} ===", flush=True)
                y = extract_month(
                    Path(meta["path"]),
                    out,
                    min_tc=min_tc,
                    target_candidates=target_cand,
                    candidates_so_far=total,
                    month_index=i,
                )
                y["source"] = meta["name"]
                month_yields.append(y)
                total += y["candidates"]
                print(json.dumps(y, indent=2), flush=True)
                if total >= target_cand:
                    break
        partial = materialize(args.nabla_tune, candidates_path, args.out_dir)

    sample_path = args.out_dir / "sample_20k.epd"
    sample_sha = write_sample(args.out_dir / "train.epd", sample_path, 20000)
    files = {
        "train.epd": sha256_file(args.out_dir / "train.epd"),
        "val.epd": sha256_file(args.out_dir / "val.epd"),
        "test.epd": sha256_file(args.out_dir / "test.epd"),
        "sample_20k.epd": sample_sha,
    }
    suite = args.out_dir / "suite_1k.epd"
    if suite.exists():
        files["suite_1k.epd"] = sha256_file(suite)

    tc_mix = {"rapid_classical": 0, "blitz": 0}
    for y in month_yields:
        for k, v in y.get("tc_mix_games", {}).items():
            tc_mix[k] = tc_mix.get(k, 0) + v

    manifest = {
        "version": "texel-v2.1",
        "seed": SEED,
        "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "sources": sources,
        "filters": {
            "rated_standard": True,
            "min_rating_both": MIN_RATING,
            "termination": "Normal",
            "time_control": {
                "estimate": "base + 40 * increment",
                "rapid_classical_min_seconds": MIN_TC_RC,
                "include_blitz": include_blitz,
                "blitz_min_seconds_if_included": MIN_TC_BLITZ,
            },
            "min_ply": MIN_PLY,
            "skip_in_check": True,
            "is_truly_quiet": "L1 static == qsearch with Params::default v0.1; EPD frozen",
            "max_positions_per_game": MAX_POS_PER_GAME,
            "dedupe": "zobrist global before split; mean label; first game in file order",
            "split": "by game 90/5/5 seed 20261208",
            "label": "game result White POV {1, 0.5, 0}",
            "exclusions": "books/suites/bench/Exp6/7 Zobrist keys when provided to materialize",
        },
        "tc_mix": tc_mix,
        "tc_mix_note": (
            "HEADLINE FALLBACK: rapid/classical + blitz"
            if include_blitz
            else "rapid/classical only"
        ),
        "month_yields": month_yields,
        "materialize": partial,
        "output_sha256": files,
        "counts": partial.get("counts"),
        "wdl": partial.get("wdl"),
        "phi_buckets": partial.get("phi_buckets"),
    }
    man_path = args.out_dir / "manifest.json"
    man_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {man_path}", flush=True)
    if include_blitz:
        print("HEADLINE: tc_mix includes blitz fallback", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
