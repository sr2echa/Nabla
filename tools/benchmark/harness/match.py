"""Match runner: colour-reversed pairs, GSPRT updates, envelope collection."""

from __future__ import annotations

import json
import pathlib
import re
import subprocess
import time
from dataclasses import asdict
from typing import Any

from .config import (
    ART_DIR,
    BOOK_8MOVES,
    CONCURRENCY,
    FASTCHESS,
    GSPRT_DEFAULTS,
    HASH_MB,
    MAX_GAMES,
    NABLA,
    THREADS,
    TC_SHORT,
    EngineConfig,
    engine_fastchess_args,
)
from .envelope import MoveRecord, build_envelope, check_envelope
from .gsprt import GSPRT, GSPRTConfig

TELEMETRY_RE = re.compile(
    r"nabla_telemetry level=(\d+) param_hash=([0-9a-f]+) "
    r"evaluations=(\d+) nodes=(\d+) seldepth=(\d+)"
)
# fastchess engine log: `[Engine] …  Nabla-L0-A ---> info string nabla_telemetry …`
ENGINE_TELEMETRY_RE = re.compile(
    r"\s(\S+)\s+--->\s+info string nabla_telemetry level=(\d+) param_hash=([0-9a-f]+) "
    r"evaluations=(\d+) nodes=(\d+) seldepth=(\d+)"
)


def ensure_dirs() -> None:
    ART_DIR.mkdir(parents=True, exist_ok=True)


def compress_pgn(pgn_path: pathlib.Path) -> dict[str, Any]:
    """Compress a PGN with zstd; refuse to leave >5 MB committed artifacts.

    Returns size metadata. The ``.pgn.zst`` sits under artifacts/ (gitignored
    via benchmarks/harness/artifacts pattern or reported only).
    """
    import zstandard as zstd

    raw = pgn_path.read_bytes()
    raw_size = len(raw)
    cctx = zstd.ZstdCompressor(level=10)
    compressed = cctx.compress(raw)
    out = pgn_path.with_suffix(pgn_path.suffix + ".zst")
    out.write_bytes(compressed)
    return {
        "pgn": str(pgn_path),
        "pgn_zst": str(out),
        "raw_bytes": raw_size,
        "zst_bytes": len(compressed),
        "raw_mb": round(raw_size / (1024 * 1024), 3),
        "zst_mb": round(len(compressed) / (1024 * 1024), 3),
        "over_5mb_raw": raw_size > 5 * 1024 * 1024,
        "over_5mb_zst": len(compressed) > 5 * 1024 * 1024,
    }


def parse_telemetry_from_log(log_text: str) -> list[MoveRecord]:
    out: list[MoveRecord] = []
    for m in ENGINE_TELEMETRY_RE.finditer(log_text):
        out.append(
            MoveRecord(
                engine=m.group(1),
                level=int(m.group(2)),
                param_hash=m.group(3),
                evaluations=int(m.group(4)),
                nodes=int(m.group(5)),
                seldepth=int(m.group(6)),
            )
        )
    if out:
        return out
    # Fallback: bare telemetry lines (direct UCI probe, no engine name).
    for m in TELEMETRY_RE.finditer(log_text):
        out.append(
            MoveRecord(
                level=int(m.group(1)),
                param_hash=m.group(2),
                evaluations=int(m.group(3)),
                nodes=int(m.group(4)),
                seldepth=int(m.group(5)),
            )
        )
    return out


def compress_and_cull_log(log_path: pathlib.Path) -> dict[str, Any]:
    """zstd-compress an engine log; delete the raw file if > 5 MB."""
    if not log_path.exists():
        return {}
    import zstandard as zstd

    raw = log_path.read_bytes()
    raw_size = len(raw)
    out = log_path.with_suffix(log_path.suffix + ".zst")
    out.write_bytes(zstd.ZstdCompressor(level=10).compress(raw))
    meta = {
        "log": str(log_path),
        "log_zst": str(out),
        "raw_bytes": raw_size,
        "zst_bytes": out.stat().st_size,
        "raw_mb": round(raw_size / (1024 * 1024), 3),
        "zst_mb": round(out.stat().st_size / (1024 * 1024), 3),
    }
    if raw_size > 5 * 1024 * 1024:
        log_path.unlink(missing_ok=True)
        meta["raw_deleted"] = True
    else:
        meta["raw_deleted"] = False
    return meta


def parse_fastchess_summary(stdout: str) -> dict[str, Any]:
    g_m = re.findall(
        r"Games:\s*(\d+),\s*Wins:\s*(\d+),\s*Losses:\s*(\d+),\s*Draws:\s*(\d+)",
        stdout,
    )
    p_m = re.findall(
        r"Ptnml\(0-2\):\s*\[(\d+),\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+)\]",
        stdout,
    )
    llr_m = re.findall(
        r"LLR:\s*([+-]?\d+(?:\.\d+)?)\s*\(([^)]+)\)\s*(?:\[([^\]]+)\])?",
        stdout,
    )
    # Also catch "SPRT: llr ..." variants used by some fastchess versions.
    if not g_m or not p_m:
        raise RuntimeError(f"Could not parse fastchess summary:\n{stdout[-1200:]}")
    games, wins, losses, draws = (int(x) for x in g_m[-1])
    ptnml = [int(x) for x in p_m[-1]]
    llr_info = None
    if llr_m:
        llr_info = {"llr": float(llr_m[-1][0]), "raw": llr_m[-1]}
    return {
        "games": games,
        "wins": wins,
        "losses": losses,
        "draws": draws,
        "ptnml": ptnml,
        "fastchess_llr": llr_info,
    }


def count_book_positions(book: pathlib.Path) -> int:
    text = book.read_text(encoding="utf-8", errors="replace")
    if book.suffix.lower() == ".epd":
        return sum(1 for line in text.splitlines() if line.strip() and not line.startswith("#"))
    return len(re.findall(r'\[Event "', text))


def run_fixed_match(
    tag: str,
    eng_a: EngineConfig,
    eng_b: EngineConfig,
    *,
    mode: str = "clock",
    level: int | None = None,
    tc: str = TC_SHORT,
    nodes_a: int | None = None,
    nodes_b: int | None = None,
    book: pathlib.Path = BOOK_8MOVES,
    seed: int,
    games: int = 40,
    concurrency: int = 2,
) -> dict[str, Any]:
    """Fixed-length colour-reversed match (no SPRT) for envelope calibration."""
    ensure_dirs()
    rounds = max(1, games // 2)
    out_dir = ART_DIR / tag
    out_dir.mkdir(parents=True, exist_ok=True)
    pgn_path = out_dir / f"{tag}.pgn"
    log_path = out_dir / f"{tag}.log"
    fmt = "epd" if book.suffix.lower() == ".epd" else "pgn"
    rounds = min(rounds, count_book_positions(book))

    if mode == "nodes":
        args_a = engine_fastchess_args(eng_a, nodes=nodes_a)
        args_b = engine_fastchess_args(eng_b, nodes=nodes_b)
    else:
        args_a = engine_fastchess_args(eng_a, tc=tc)
        args_b = engine_fastchess_args(eng_b, tc=tc)

    cmd = [
        str(FASTCHESS),
        *args_a,
        *args_b,
        "-openings",
        f"file={book}",
        f"format={fmt}",
        "order=random",
        "-srand",
        str(seed),
        "-rounds",
        str(rounds),
        "-repeat",
        "-concurrency",
        str(concurrency),
        "-pgnout",
        f"file={pgn_path}",
        "append=false",
        "nodes=true",
        "-log",
        f"file={log_path}",
        "level=info",
        "compress=false",
        "realtime=false",
        "engine=true",
    ]
    print(
        f"[harness] {tag}: fixed {rounds*2}g calibration mode={mode} seed={seed}",
        flush=True,
    )
    t0 = time.perf_counter()
    env = {**__import__("os").environ, "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=str(out_dir))
    elapsed = time.perf_counter() - t0
    stdout = proc.stdout + "\n" + proc.stderr
    (out_dir / f"{tag}.stdout.txt").write_text(stdout, encoding="utf-8")
    if proc.returncode != 0 and "Games:" not in stdout:
        raise RuntimeError(f"fastchess failed for {tag}:\n{stdout[-1500:]}")

    summary = parse_fastchess_summary(stdout)
    log_blob = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
    records = parse_telemetry_from_log(log_blob)
    if not records:
        records = parse_telemetry_from_log(stdout)
    use_level = level
    if use_level is None and eng_a.options.get("Level") is not None:
        use_level = int(eng_a.options["Level"])
    filtered = [r for r in records if use_level is None or r.level == use_level] or records
    env_obj = build_envelope(filtered, level=use_level) if filtered else None
    pgn_meta = compress_pgn(pgn_path) if pgn_path.exists() else {}
    if pgn_meta.get("over_5mb_raw"):
        pgn_path.unlink(missing_ok=True)
        pgn_meta["raw_deleted"] = True
    log_meta = compress_and_cull_log(log_path)
    result = {
        "tag": tag,
        "mode": mode,
        "seed": seed,
        "wall_s": round(elapsed, 2),
        "fastchess": summary,
        "pgn": pgn_meta,
        "log": log_meta,
        "telemetry_moves": len(records),
        "candidate_envelope": None if env_obj is None else env_obj.to_dict(),
        "cmd": cmd,
    }
    (out_dir / f"{tag}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def run_gsprt_match(
    tag: str,
    eng_a: EngineConfig,
    eng_b: EngineConfig,
    *,
    mode: str = "clock",  # clock | nodes
    level: int | None = None,
    tc: str = TC_SHORT,
    nodes_a: int | None = None,
    nodes_b: int | None = None,
    book: pathlib.Path = BOOK_8MOVES,
    seed: int,
    max_games: int = MAX_GAMES,
    gsprt_cfg: GSPRTConfig | None = None,
    concurrency: int = 2,
    expected_param_hash: str | None = None,
    baseline_envelope: dict[str, Any] | None = None,
    collect_debug: bool = True,
) -> dict[str, Any]:
    """Run a colour-reversed GSPRT match via fastchess.

    Uses ``-repeat`` (colour reverse) and ``order=random`` with a fixed seed so
    openings are a reproducible sample without replacement within the drawn
    subset. Hash=16 / Threads=1 are set on Stockfish via EngineConfig; Nabla
    has no Hash option. Adjudication is left at fastchess default of none
    (we do not pass ``-resign`` / ``-draw``).
    """
    ensure_dirs()
    cfg = gsprt_cfg or GSPRTConfig(**GSPRT_DEFAULTS, max_games=max_games)
    rounds = max_games // 2  # each round = 2 games (colour reverse)

    out_dir = ART_DIR / tag
    out_dir.mkdir(parents=True, exist_ok=True)
    pgn_path = out_dir / f"{tag}.pgn"
    log_path = out_dir / f"{tag}.log"
    llr_path = out_dir / f"{tag}.llr.jsonl"

    na = nodes_a
    nb = nodes_b
    if mode == "nodes":
        if na is None or nb is None:
            raise ValueError("nodes mode requires nodes_a and nodes_b")
        args_a = engine_fastchess_args(eng_a, nodes=na)
        args_b = engine_fastchess_args(eng_b, nodes=nb)
    else:
        args_a = engine_fastchess_args(eng_a, tc=tc)
        args_b = engine_fastchess_args(eng_b, tc=tc)

    fmt = "epd" if book.suffix.lower() == ".epd" else "pgn"
    n_book = count_book_positions(book)
    # Sample without replacement: ask for at most n_book rounds.
    rounds = min(rounds, n_book)

    cmd = [
        str(FASTCHESS),
        *args_a,
        *args_b,
        "-openings",
        f"file={book}",
        f"format={fmt}",
        "order=random",
        "-srand",
        str(seed),
        "-rounds",
        str(rounds),
        "-repeat",
        "-concurrency",
        str(concurrency),
        "-pgnout",
        f"file={pgn_path}",
        "append=false",
        "nodes=true",
        "-sprt",
        f"elo0={cfg.elo0}",
        f"elo1={cfg.elo1}",
        f"alpha={cfg.alpha}",
        f"beta={cfg.beta}",
        "model=normalized",
    ]
    if collect_debug:
        # Capture UCI chatter so nabla_telemetry lines are available.
        cmd += [
            "-log",
            f"file={log_path}",
            "level=info",
            "compress=false",
            "realtime=false",
            "engine=true",
        ]

    print(
        f"[harness] {tag}: {eng_a.name} vs {eng_b.name} "
        f"mode={mode} max_games={rounds*2} seed={seed} "
        f"sprt=[{cfg.elo0},{cfg.elo1}] α={cfg.alpha} β={cfg.beta}",
        flush=True,
    )
    t0 = time.perf_counter()
    env = {
        **dict(**{k: v for k, v in __import__("os").environ.items()}),
        "OMP_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
    }
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=str(out_dir))
    elapsed = time.perf_counter() - t0
    stdout = proc.stdout + "\n" + proc.stderr
    (out_dir / f"{tag}.stdout.txt").write_text(stdout, encoding="utf-8")
    if proc.returncode != 0 and "Games:" not in stdout:
        raise RuntimeError(
            f"fastchess failed ({proc.returncode}) for {tag}:\n{stdout[-1500:]}"
        )

    summary = parse_fastchess_summary(stdout)
    gsprt = GSPRT(config=cfg)
    gsprt.ptnml = list(summary["ptnml"])
    gsprt.wins = summary["wins"]
    gsprt.losses = summary["losses"]
    gsprt.draws = summary["draws"]
    gsprt.recompute()
    # If fastchess stopped early on SPRT, prefer its stopping decision when LLR
    # already crossed; our recompute confirms.
    gsprt_sum = gsprt.summary()

    # Per-pair LLR log (reconstructed from final pentanomial is not sequential;
    # log the final state and any LLR lines fastchess printed).
    llr_entries = []
    for line in stdout.splitlines():
        if "LLR" in line or "SPRT" in line or "Ptnml" in line:
            llr_entries.append({"wall_s": round(elapsed, 3), "line": line.strip()})
    llr_entries.append({"final": gsprt_sum})
    with llr_path.open("w", encoding="utf-8") as fh:
        for e in llr_entries:
            fh.write(json.dumps(e) + "\n")

    pgn_meta: dict[str, Any] = {}
    if pgn_path.exists():
        pgn_meta = compress_pgn(pgn_path)
        if pgn_meta["over_5mb_raw"]:
            pgn_path.unlink(missing_ok=True)
            pgn_meta["raw_deleted"] = True
        else:
            pgn_meta["raw_deleted"] = False

    # Telemetry / envelope — parse BEFORE culling the raw log.
    telemetry_records: list[MoveRecord] = []
    if log_path.exists():
        log_blob = log_path.read_text(encoding="utf-8", errors="replace")
        telemetry_records = parse_telemetry_from_log(log_blob)
    if not telemetry_records:
        telemetry_records = parse_telemetry_from_log(stdout)
    log_meta = compress_and_cull_log(log_path)

    envelope_result = None
    candidate_env = None
    baseline_env_used = None
    level_audit: dict[str, Any] = {}
    if telemetry_records:
        use_level = level
        if use_level is None and eng_a.options.get("Level") is not None:
            use_level = int(eng_a.options["Level"])
        by_level: dict[int, int] = {}
        for r in telemetry_records:
            by_level[r.level] = by_level.get(r.level, 0) + 1
        unexpected = []
        if use_level is not None:
            for lvl, n in by_level.items():
                if lvl == use_level:
                    continue
                if use_level == 2 and lvl == 1 and mode == "clock":
                    continue  # documented low-time fallback (03 §7)
                unexpected.append(f"level={lvl} count={n}")
        level_audit = {
            "configured_level": use_level,
            "counts": by_level,
            "unexpected": unexpected,
            "low_time_fallback_l2_to_l1": by_level.get(1, 0)
            if use_level == 2 and mode == "clock"
            else 0,
        }
        filtered = [
            r for r in telemetry_records if use_level is None or r.level == use_level
        ] or telemetry_records

        recs_a = [r for r in filtered if r.engine == eng_a.name]
        recs_b = [r for r in filtered if r.engine == eng_b.name]
        if recs_a and recs_b:
            # Same-run A-vs-B: matched opening mix; primary gate for A-vs-A.
            gate_mode = "same_run_a_vs_b"
            baseline_env_used = build_envelope(recs_a, level=use_level)
            candidate_env = build_envelope(recs_b, level=use_level)
            envelope_result = check_envelope(
                candidate_env,
                baseline_env_used,
                expected_level=use_level,
                expected_param_hash=expected_param_hash or baseline_env_used.param_hash,
            ).to_dict()
        elif baseline_envelope is not None:
            from .envelope import Envelope

            gate_mode = "external_baseline"
            candidate_env = build_envelope(filtered, level=use_level)
            baseline_env_used = Envelope.from_dict(baseline_envelope)
            envelope_result = check_envelope(
                candidate_env,
                baseline_env_used,
                expected_level=use_level,
                expected_param_hash=expected_param_hash or baseline_env_used.param_hash,
            ).to_dict()
        else:
            gate_mode = "self"
            candidate_env = build_envelope(filtered, level=use_level)
            baseline_env_used = candidate_env
            envelope_result = check_envelope(
                candidate_env,
                candidate_env,
                expected_level=use_level,
                expected_param_hash=expected_param_hash or candidate_env.param_hash,
            ).to_dict()
        envelope_result["gate_mode"] = gate_mode
        if unexpected:
            envelope_result["passed"] = False
            envelope_result.setdefault("failures", []).extend(
                f"unexpected telemetry {u}" for u in unexpected
            )

    result = {
        "tag": tag,
        "engine_a": eng_a.name,
        "engine_b": eng_b.name,
        "mode": mode,
        "tc": tc if mode == "clock" else None,
        "nodes_a": na if mode == "nodes" else None,
        "nodes_b": nb if mode == "nodes" else None,
        "book": book.name,
        "book_positions": n_book,
        "seed": seed,
        "threads": THREADS,
        "hash_mb": HASH_MB,
        "concurrency": concurrency,
        "adjudication": "none",
        "wall_s": round(elapsed, 2),
        "cmd": cmd,
        "gsprt": gsprt_sum,
        "fastchess": summary,
        "pgn": pgn_meta,
        "telemetry_moves": len(telemetry_records),
        "level_audit": level_audit,
        "envelope": envelope_result,
        "candidate_envelope": None if candidate_env is None else candidate_env.to_dict(),
        "baseline_envelope_used": None
        if baseline_env_used is None
        else baseline_env_used.to_dict(),
        "log": log_meta,
        "llr_log": str(llr_path.relative_to(pathlib.Path(__file__).resolve().parents[3])),
    }
    (out_dir / f"{tag}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(
        f"  -> games={gsprt_sum['games']} W/L/D={gsprt_sum['wins']}/{gsprt_sum['losses']}/{gsprt_sum['draws']} "
        f"ptnml={gsprt_sum['ptnml']} elo={gsprt_sum['elo']} "
        f"LLR={gsprt_sum['llr']} bounds=[{gsprt_sum['lower_bound']},{gsprt_sum['upper_bound']}] "
        f"decision={gsprt_sum['decision']} ({elapsed:.1f}s)",
        flush=True,
    )
    return result


def load_bench_fens() -> list[str]:
    """Exact 16 FENs from ``crates/nabla-uci`` ``BENCH`` (architecture 05)."""
    from .config import ROOT

    uci_src = ROOT / "crates" / "nabla-uci" / "src" / "main.rs"
    text = uci_src.read_text(encoding="utf-8")
    bench_region = text.split("const BENCH", 1)[1].split(";", 1)[0]
    fens = re.findall(r'"([^"]+)"', bench_region)
    if len(fens) != 16:
        raise RuntimeError(f"expected 16 bench FENs, got {len(fens)}")
    return fens


def build_baseline_envelope_from_uci(
    level: int,
    *,
    nodes: int | None = None,
    movetime_ms: int | None = 50,
) -> dict[str, Any]:
    """Probe Nabla over UCI on the 16-position bench to seed a Level envelope.

    Match-play envelopes are preferred for the gate (similar position mix);
    this probe is used for telemetry bit-identity checks and as a fallback.
    """
    fens = load_bench_fens()
    proc = subprocess.Popen(
        [str(NABLA)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdin and proc.stdout
    cmds = [
        "uci",
        f"setoption name Level value {level}",
        "setoption name Temperature value 0",
        "setoption name Telemetry value true",
        "isready",
    ]
    for fen in fens:
        go = f"go nodes {nodes}" if nodes is not None else f"go movetime {movetime_ms}"
        cmds += [f"position fen {fen}", go]
    cmds.append("quit")
    out, _ = proc.communicate("\n".join(cmds) + "\n", timeout=120)
    records = parse_telemetry_from_log(out)
    if not records:
        raise RuntimeError(f"no telemetry from baseline probe L{level}:\n{out[-800:]}")
    env = build_envelope(records, level=level)
    return env.to_dict()


def verify_telemetry_bit_identity(level: int = 2) -> dict[str, Any]:
    """Confirm Telemetry on/off does not change bestmove on the 16-position bench."""
    fens = load_bench_fens()

    def run(telemetry: bool) -> list[str]:
        proc = subprocess.Popen(
            [str(NABLA)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        assert proc.stdin and proc.stdout
        cmds = [
            "uci",
            f"setoption name Level value {level}",
            "setoption name Temperature value 0",
            f"setoption name Telemetry value {'true' if telemetry else 'false'}",
            "isready",
        ]
        for fen in fens:
            # Fixed nodes keeps the budget path identical regardless of wall time.
            cmds += [f"position fen {fen}", "go nodes 100000"]
        cmds.append("quit")
        out, _ = proc.communicate("\n".join(cmds) + "\n", timeout=180)
        moves = re.findall(r"^bestmove (\S+)", out, flags=re.M)
        return moves

    off = run(False)
    on = run(True)
    ok = off == on and len(off) == 16
    return {
        "level": level,
        "positions": 16,
        "moves_off": off,
        "moves_on": on,
        "bit_identical": ok,
    }
