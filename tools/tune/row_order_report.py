#!/usr/bin/env python3
"""Train EPD row-order and time-control mix report (plan §4)."""

from __future__ import annotations

import argparse
import hashlib
import io
import struct
import sys
from pathlib import Path
from urllib.request import urlopen

import chess.pgn

PGN_URL = "https://database.lichess.org/standard/lichess_db_standard_rated_2020-01.pgn.zst"
PGN_SHA256_EXPECTED = (
    "8849b7c81f0a0d8815dd3166b6ee1648818b9670fc90e262da8f1599db389f3c"
)
TRAIN_SHA256_EXPECTED = "59a05ea97280fdf2f3d581b3dc3c0fb2afb6b6c7cc316ae43dd7de9dcbddc5a2"
SEED = 20261208
SAMPLE_M = 100_000
MIN_TC_RC = 480
MIN_TC_BLITZ = 180

# Manifest reference (validation).
MANIFEST_TC_MIX = {"rapid_classical": 4879, "blitz": 298501}
MANIFEST_TRAIN_ROWS = 899_984
MANIFEST_TRAIN_GAMES = 174_009


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            buf = f.read(chunk)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"downloading {url} -> {dest}", flush=True)
    with urlopen(url) as resp, dest.open("wb") as out:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)


def ensure_pgn(cache_dir: Path) -> Path | None:
    name = PGN_URL.rsplit("/", 1)[-1]
    path = cache_dir / name
    candidates = [
        path,
        Path("/tmp/lichess") / name,
    ]
    for p in candidates:
        if p.exists() and p.stat().st_size > 0:
            digest = sha256_file(p)
            if digest != PGN_SHA256_EXPECTED:
                print(
                    f"error: {p} sha256 {digest} != expected {PGN_SHA256_EXPECTED}",
                    file=sys.stderr,
                )
                return None
            print(f"PGN source OK: {p} ({p.stat().st_size} bytes)", flush=True)
            return p
    try:
        download(PGN_URL, path)
        digest = sha256_file(path)
        if digest != PGN_SHA256_EXPECTED:
            print(f"error: downloaded PGN sha256 mismatch: {digest}", file=sys.stderr)
            return None
        return path
    except OSError as e:
        print(
            f"error: could not fetch pinned PGN ({PGN_URL}): {e}\n"
            "Place the file under /tmp/lichess/ or pass --cache-dir with a verified copy.",
            file=sys.stderr,
        )
        return None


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


def tc_class(tc: str) -> str:
    secs = tc_seconds(tc)
    if secs is None:
        return "unknown"
    if secs >= MIN_TC_RC:
        return "rapid_classical"
    if secs >= MIN_TC_BLITZ:
        return "blitz"
    return "other"


def splitmix64_next(state: int) -> tuple[int, int]:
    state = (state + 0x9E3779B97F4A7C15) & ((1 << 64) - 1)
    z = state
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & ((1 << 64) - 1)
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & ((1 << 64) - 1)
    out = (z ^ (z >> 31)) & ((1 << 64) - 1)
    return state, out


def sample_indices(seed: int, n: int, m: int) -> list[int]:
    assert m <= n
    if m == 0:
        return []
    if m == n:
        return list(range(n))
    st = seed
    idx = list(range(n))
    for i in range(m):
        st, r = splitmix64_next(st)
        j = i + ((r * (n - i)) >> 64)
        idx[i], idx[j] = idx[j], idx[i]
    out = sorted(idx[:m])
    return out


def index_sha256(indices: list[int]) -> str:
    h = hashlib.sha256()
    for x in indices:
        h.update(struct.pack("<Q", x))
    return h.hexdigest()


def stream_train_epd(path: Path) -> tuple[list[str], list[str], int]:
    """Return per-row game_id, unique games in first-appearance order, row count."""
    row_game_ids: list[str] = []
    games_order: list[str] = []
    seen_games: set[str] = set()
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = [p.strip() for p in line.split(";")]
            gid = parts[2] if len(parts) >= 3 else ""
            row_game_ids.append(gid)
            if gid and gid not in seen_games:
                seen_games.add(gid)
                games_order.append(gid)
    return row_game_ids, games_order, len(row_game_ids)


def site_key_from_game_id(gid: str) -> str:
    if ":" in gid:
        return gid.split(":", 1)[1]
    return gid


def load_pgn_headers(pgn_zst: Path) -> dict[str, dict[str, str]]:
    try:
        import zstandard as zstd
    except ImportError:
        print("error: zstandard required to read .pgn.zst", file=sys.stderr)
        return {}

    meta: dict[str, dict[str, str]] = {}
    dctx = zstd.ZstdDecompressor()
    with pgn_zst.open("rb") as raw, dctx.stream_reader(raw) as reader:
        tfile = io.TextIOWrapper(reader, encoding="utf-8", errors="replace")
        while True:
            game = chess.pgn.read_game(tfile)
            if game is None:
                break
            h = game.headers
            site = h.get("Site", "").strip()
            if not site:
                continue
            meta[site] = {
                "UTCDate": h.get("UTCDate", ""),
                "UTCTime": h.get("UTCTime", ""),
                "TimeControl": h.get("TimeControl", ""),
            }
    return meta


def game_meta(
    game_id: str, pgn_index: dict[str, dict[str, str]]
) -> dict[str, str]:
    key = site_key_from_game_id(game_id)
    if key in pgn_index:
        return pgn_index[key]
    return {"UTCDate": "?", "UTCTime": "?", "TimeControl": "?"}


def utc_timestamp(meta: dict[str, str]) -> int | None:
    d = meta.get("UTCDate", "")
    t = meta.get("UTCTime", "")
    if not d or d == "?" or not t or t == "?":
        return None
    try:
        y, mo, da = (int(x) for x in d.split("."))
        hh, mm, ss = (int(x) for x in t.split(":"))
        return y * 10_000_000_000 + mo * 100_000_000 + da * 1_000_000 + hh * 10_000 + mm * 100 + ss
    except (ValueError, TypeError):
        return None


def tc_mix_for_games(game_ids: list[str], pgn_index: dict[str, dict[str, str]]) -> dict[str, int]:
    mix = {"rapid_classical": 0, "blitz": 0, "unknown": 0, "other": 0}
    for gid in game_ids:
        tc = game_meta(gid, pgn_index).get("TimeControl", "")
        mix[tc_class(tc)] = mix.get(tc_class(tc), 0) + 1
    return mix


def print_game_block(title: str, games: list[str], pgn_index: dict[str, dict[str, str]]) -> None:
    print(f"\n{title} ({len(games)} games shown)")
    for gid in games:
        meta = game_meta(gid, pgn_index)
        cls = tc_class(meta.get("TimeControl", ""))
        print(
            f"  {gid}\n"
            f"    UTCDate={meta['UTCDate']} UTCTime={meta['UTCTime']} "
            f"TimeControl={meta['TimeControl']} class={cls}"
        )


def spearman(x: list[float], y: list[float]) -> float | None:
    n = len(x)
    if n < 2 or n != len(y):
        return None

    def ranks(vals: list[float]) -> list[float]:
        order = sorted(range(n), key=lambda i: vals[i])
        r = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and vals[order[j + 1]] == vals[order[i]]:
                j += 1
            avg = (i + j) / 2.0 + 1.0
            for k in range(i, j + 1):
                r[order[k]] = avg
            i = j + 1
        return r

    rx = ranks(x)
    ry = ranks(y)
    mx = sum(rx) / n
    my = sum(ry) / n
    num = sum((rx[i] - mx) * (ry[i] - my) for i in range(n))
    denx = sum((rx[i] - mx) ** 2 for i in range(n)) ** 0.5
    deny = sum((ry[i] - my) ** 2 for i in range(n)) ** 0.5
    if denx == 0 or deny == 0:
        return None
    return num / (denx * deny)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--train-epd",
        type=Path,
        default=Path("tune/data/train.epd"),
        help="Train EPD path (default: tune/data/train.epd)",
    )
    ap.add_argument(
        "--cache-dir",
        type=Path,
        default=Path("/tmp/lichess"),
        help="Directory for pinned Lichess .pgn.zst",
    )
    args = ap.parse_args()

    if not args.train_epd.exists():
        print(f"error: missing {args.train_epd}", file=sys.stderr)
        return 1
    train_digest = sha256_file(args.train_epd)
    print(f"train.epd sha256: {train_digest}")
    if train_digest != TRAIN_SHA256_EXPECTED:
        print(
            f"warning: expected train sha256 {TRAIN_SHA256_EXPECTED}",
            file=sys.stderr,
        )

    pgn_path = ensure_pgn(args.cache_dir)
    if pgn_path is None:
        print(
            "Stopping: pinned PGN source unavailable; cannot resolve UTC/TC headers.",
            file=sys.stderr,
        )
        return 1

    print("Indexing PGN headers (Site → UTCDate/UTCTime/TimeControl)...", flush=True)
    pgn_index = load_pgn_headers(pgn_path)
    print(f"  {len(pgn_index)} games indexed from PGN", flush=True)

    row_gids, games_order, n_rows = stream_train_epd(args.train_epd)
    print(f"train rows: {n_rows}, unique games (first appearance): {len(games_order)}")
    if n_rows != MANIFEST_TRAIN_ROWS:
        print(
            f"warning: row count {n_rows} != manifest {MANIFEST_TRAIN_ROWS}",
            file=sys.stderr,
        )
    if len(games_order) != MANIFEST_TRAIN_GAMES:
        print(
            f"warning: game count {len(games_order)} != manifest {MANIFEST_TRAIN_GAMES}",
            file=sys.stderr,
        )

    print_game_block("First 5 games (full train)", games_order[:5], pgn_index)
    print_game_block("Last 5 games (full train)", games_order[-5:], pgn_index)

    games_100k: list[str] = []
    seen: set[str] = set()
    for gid in row_gids[:100_000]:
        if gid and gid not in seen:
            seen.add(gid)
            games_100k.append(gid)
    print_game_block("First 5 games among first 100k rows", games_100k[:5], pgn_index)
    print_game_block("Last 5 games among first 100k rows", games_100k[-5:], pgn_index)

    mix_full = tc_mix_for_games(games_order, pgn_index)
    mix_100k = tc_mix_for_games(games_100k, pgn_index)
    sample_idx = sample_indices(SEED, n_rows, min(SAMPLE_M, n_rows))
    sample_games: list[str] = []
    seen_s: set[str] = set()
    for i in sample_idx:
        gid = row_gids[i]
        if gid and gid not in seen_s:
            seen_s.add(gid)
            sample_games.append(gid)
    mix_sample = tc_mix_for_games(sample_games, pgn_index)

    print("\ntc_mix (unique games):")
    print(f"  first 100k rows: {mix_100k}")
    print(f"  full train:      {mix_full}")
    print(f"  seeded sample m={SAMPLE_M} seed={SEED}: {mix_sample}")
    print(f"  index_sha256 (seeded): {index_sha256(sample_idx)}")
    print(f"  manifest month tc_mix (source games): {MANIFEST_TC_MIX}")

    ts_rows: list[int | None] = []
    for i, gid in enumerate(row_gids):
        ts_rows.append(utc_timestamp(game_meta(gid, pgn_index)))
    usable = [(float(i), float(t)) for i, t in enumerate(ts_rows) if t is not None]
    if len(usable) >= 2:
        xs, ys = zip(*usable)
        rho = spearman(list(xs), list(ys))
        mono = sum(
            1 for i in range(1, len(ts_rows))
            if ts_rows[i] is not None
            and ts_rows[i - 1] is not None
            and ts_rows[i] >= ts_rows[i - 1]
        )
        frac_mono = mono / max(len(ts_rows) - 1, 1)
        print(f"\nSpearman(row_index, UTC timestamp) = {rho:.4f} (n={len(usable)})")
        print(f"fraction consecutive non-decreasing UTC: {frac_mono:.4f}")
    else:
        rho = None
        frac_mono = 0.0
        print("\nSpearman: insufficient UTC metadata on rows")

    def blitz_share(mix: dict[str, int]) -> float:
        total = sum(mix.values()) or 1
        return mix.get("blitz", 0) / total

    n10 = max(1, len(games_order) // 10)
    first10 = games_order[:n10]
    last10 = games_order[-n10:]
    share_first = blitz_share(tc_mix_for_games(first10, pgn_index))
    share_last = blitz_share(tc_mix_for_games(last10, pgn_index))
    print(
        f"blitz share first 10% games: {share_first:.4f}  "
        f"last 10% games: {share_last:.4f}"
    )

    structured = (
        rho is not None
        and rho > 0.5
        and frac_mono > 0.9
        and share_last >= share_first
    )
    print("\nConclusion:")
    print(
        f"Train EPD row order spans {n_rows} quiet positions from {len(games_order)} games "
        f"materialized after global Zobrist dedupe and a 90/5/5 game split (seed {SEED}). "
        f"The pinned January 2020 Lichess month contributed "
        f"{MANIFEST_TC_MIX['blitz']} blitz and "
        f"{MANIFEST_TC_MIX['rapid_classical']} rapid/classical source games "
        f"(blitz fallback headline in manifest). "
        f"Spearman ρ(row, UTC)≈{(rho if rho is not None else float('nan')):.3f} and "
        f"{frac_mono:.1%} consecutive rows with "
        f"non-decreasing UTC timestamps "
        f"{'support' if structured else 'do not strongly support'} strict calendar-file order; "
        f"blitz share rises from {share_first:.1%} (first decile of games) to "
        f"{share_last:.1%} (last decile), matching extraction order through a "
        f"blitz-inclusive scan of the month file. "
        f"tc_mix on the first 100k training rows vs the seeded Hessian subsample "
        f"should be compared before assuming identical time-control bias."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())