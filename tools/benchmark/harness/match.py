"""Primary-track GSPRT match runner (N-B / N-D / S7)."""

from __future__ import annotations

import json
import pathlib
import re
import subprocess
import time
from typing import Any

from .book import assert_confirmatory_order
from .config import (
    ART_DIR,
    BOOK_8MOVES_SHUF,
    CONCURRENCY,
    FASTCHESS,
    HASH_MB,
    NABLA,
    PRIMARY_NODES,
    PRIMARY_TC,
    PRIMARY_TRACK,
    THREADS,
    EngineConfig,
    engine_fastchess_args,
    fastchess_version,
    sha256_file,
)
from .gsprt import GSPRT, GSPRTConfig
from .registration import H5_SPRT, require_h5_ready
from .structural import MoveRecord, check_structural

# fastchess engine log: "<---" = to engine, "--->" = from engine.
ENGINE_TELEMETRY_RE = re.compile(
    r"\s(\S+)\s+--->\s+info string nabla_telemetry level=(\d+) param_hash=([0-9a-f]+) "
    r"evaluations=(\d+) nodes=(\d+) seldepth=(\d+) budget_exhausted=([01])"
)
ENGINE_POSITION_RE = re.compile(
    r"\s(\S+)\s+<---\s+position (?:fen (.+)|startpos)(?: moves (.*))?$"
)
ENGINE_GO_RE = re.compile(r"\s(\S+)\s+<---\s+go\b")
ENGINE_BEST_RE = re.compile(r"\s(\S+)\s+--->\s+bestmove (\S+)")


def ensure_dirs() -> None:
    ART_DIR.mkdir(parents=True, exist_ok=True)


def count_book_positions(book: pathlib.Path) -> int:
    text = book.read_text(encoding="utf-8", errors="replace")
    if book.suffix.lower() == ".epd" or book.name.endswith(".epd"):
        return sum(
            1 for line in text.splitlines() if line.strip() and not line.startswith("#")
        )
    return len(re.findall(r'\[Event "', text))


def compress_cull(path: pathlib.Path, kind: str) -> dict[str, Any]:
    import zstandard as zstd

    if not path.exists():
        return {}
    raw = path.read_bytes()
    out = path.with_suffix(path.suffix + ".zst")
    out.write_bytes(zstd.ZstdCompressor(level=10).compress(raw))
    meta = {
        kind: str(path),
        f"{kind}_zst": str(out),
        "raw_bytes": len(raw),
        "zst_bytes": out.stat().st_size,
        "raw_mb": round(len(raw) / (1024 * 1024), 3),
        "zst_mb": round(out.stat().st_size / (1024 * 1024), 3),
    }
    if len(raw) > 5 * 1024 * 1024:
        path.unlink(missing_ok=True)
        meta["raw_deleted"] = True
    if out.exists() and out.stat().st_size > 5 * 1024 * 1024:
        out.unlink(missing_ok=True)
        meta["zst_deleted_over_5mb"] = True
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
    if not g_m or not p_m:
        raise RuntimeError(f"Could not parse fastchess summary:\n{stdout[-1200:]}")
    games, wins, losses, draws = (int(x) for x in g_m[-1])
    return {
        "games": games,
        "wins": wins,
        "losses": losses,
        "draws": draws,
        "ptnml": [int(x) for x in p_m[-1]],
    }


def build_per_move_log(engine_log: str, out_jsonl: pathlib.Path) -> list[dict[str, Any]]:
    """Machine-readable per-move log with fen + budget_exhausted (N-B)."""
    # Track last position per engine name.
    pos: dict[str, str] = {}
    pending_go: dict[str, str] = {}
    rows: list[dict[str, Any]] = []
    for line in engine_log.splitlines():
        pm = ENGINE_POSITION_RE.search(line)
        if pm:
            eng = pm.group(1)
            if pm.group(2) is not None:
                fen = pm.group(2).strip()
                moves = (pm.group(3) or "").strip()
                pos[eng] = fen if not moves else f"{fen} moves {moves}"
            else:
                moves = (pm.group(3) or "").strip()
                pos[eng] = "startpos" if not moves else f"startpos moves {moves}"
            continue
        if ENGINE_GO_RE.search(line):
            eng = ENGINE_GO_RE.search(line).group(1)
            pending_go[eng] = pos.get(eng, "")
            continue
        tm = ENGINE_TELEMETRY_RE.search(line)
        if tm:
            eng = tm.group(1)
            rows.append(
                {
                    "engine": eng,
                    "position": pending_go.get(eng) or pos.get(eng, ""),
                    "level": int(tm.group(2)),
                    "param_hash": tm.group(3),
                    "evaluations": int(tm.group(4)),
                    "nodes": int(tm.group(5)),
                    "seldepth": int(tm.group(6)),
                    "budget_exhausted": tm.group(7) == "1",
                }
            )
            continue
        bm = ENGINE_BEST_RE.search(line)
        if bm and rows and rows[-1].get("engine") == bm.group(1) and "bestmove" not in rows[-1]:
            rows[-1]["bestmove"] = bm.group(2)
    with out_jsonl.open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")
    return rows


def records_from_move_log(rows: list[dict[str, Any]]) -> list[MoveRecord]:
    return [
        MoveRecord(
            engine=r.get("engine"),
            level=int(r["level"]),
            param_hash=r["param_hash"],
            evaluations=int(r["evaluations"]),
            nodes=int(r["nodes"]),
            seldepth=int(r["seldepth"]),
            budget_exhausted=bool(r["budget_exhausted"]),
        )
        for r in rows
    ]


def replay_budget_check(
    rows: list[dict[str, Any]],
    *,
    level: int,
    min_positions: int = 1000,
    nodes: int = PRIMARY_NODES,
) -> dict[str, Any]:
    """Replay ≥1k logged positions with go nodes=1e9; assert no budget_exhausted."""
    candidates = [
        r
        for r in rows
        if r.get("position")
        and r.get("level") == level
        and (
            r["position"].startswith("startpos")
            or "/" in r["position"]  # FEN
        )
    ]
    # Deduplicate by position string; keep order.
    seen: set[str] = set()
    uniq: list[dict[str, Any]] = []
    for r in candidates:
        p = r["position"]
        if p in seen:
            continue
        seen.add(p)
        uniq.append(r)
    sample = uniq[: max(min_positions, 0)]
    if len(sample) < min_positions:
        return {
            "ok": False,
            "reason": f"only {len(sample)} positions available for replay (need {min_positions})",
            "sampled": len(sample),
            "available": len(uniq),
        }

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
    for r in sample:
        pos = r["position"].strip()
        if pos.startswith("startpos"):
            cmds += [f"position {pos}", f"go nodes {nodes}"]
        else:
            fen = pos.split(" moves ")[0].strip()
            rest = ""
            if " moves " in pos:
                rest = " moves " + pos.split(" moves ", 1)[1]
            cmds += [f"position fen {fen}{rest}", f"go nodes {nodes}"]
    cmds.append("quit")
    out, _ = proc.communicate(
        "\n".join(cmds) + "\n", timeout=max(300, len(sample) // 2)
    )
    exhausted = len(re.findall(r"budget_exhausted=1", out))
    legacy = out.count("node budget reached")
    return {
        "ok": exhausted == 0 and legacy == 0,
        "sampled": len(sample),
        "budget_exhausted_count": exhausted,
        "legacy_budget_strings": legacy,
        "nodes": nodes,
        "level": level,
    }


def tag_pgn(
    pgn_path: pathlib.Path,
    *,
    param_hash: str,
    binary_hash: str,
    fc_version: str,
    book_hash: str,
    track: str,
    elo_model: str,
) -> None:
    if not pgn_path.exists():
        return
    text = pgn_path.read_text(encoding="utf-8", errors="replace")
    tags = (
        f'[NablaParamHash "{param_hash}"]\n'
        f'[NablaBinarySHA256 "{binary_hash}"]\n'
        f'[FastchessVersion "{fc_version}"]\n'
        f'[OpeningBookSHA256 "{book_hash}"]\n'
        f'[NablaTrack "{track}"]\n'
        f'[NablaEloModel "{elo_model}"]\n'
    )
    parts = re.split(r'(?=\[Event ")', text)
    out: list[str] = []
    for part in parts:
        if not part.strip():
            continue
        if part.lstrip().startswith("[Event "):
            lines = part.splitlines(keepends=True)
            out.append(lines[0])
            out.append(tags)
            out.extend(lines[1:])
        else:
            out.append(part)
    pgn_path.write_text("".join(out), encoding="utf-8")


def run_match(
    tag: str,
    eng_a: EngineConfig,
    eng_b: EngineConfig,
    *,
    level: int,
    book: pathlib.Path,
    seed: int,
    rounds: int,
    elo0: float,
    elo1: float,
    alpha: float,
    beta: float,
    elo_model: str,
    label: str,
    opening_order: str,
    confirmatory: bool,
    expected_param_hash: str,
    tc: str = PRIMARY_TC,
    nodes: int = PRIMARY_NODES,
    concurrency: int = CONCURRENCY,
    do_replay: bool = True,
) -> dict[str, Any]:
    ensure_dirs()
    if confirmatory:
        assert_confirmatory_order(opening_order)
        require_h5_ready()

    n_book = count_book_positions(book)
    if opening_order == "sequential":
        # With replacement over rounds > book is allowed for H5 (N-D notes ~24% dups
        # at 20k/34700) but we still record the ratio.
        pass
    else:
        if rounds > n_book:
            raise RuntimeError(
                f"S1/N-D: pairs={rounds} > book={n_book} with order={opening_order}"
            )

    out_dir = ART_DIR / tag
    out_dir.mkdir(parents=True, exist_ok=True)
    pgn_path = out_dir / f"{tag}.pgn"
    log_path = out_dir / f"{tag}.log"
    moves_path = out_dir / f"{tag}.moves.jsonl"
    llr_path = out_dir / f"{tag}.llr.jsonl"

    binary_hash = sha256_file(NABLA)
    book_hash = sha256_file(book)
    fc_ver = fastchess_version()

    args_a = engine_fastchess_args(eng_a, track=PRIMARY_TRACK, tc=tc, nodes=nodes)
    args_b = engine_fastchess_args(eng_b, track=PRIMARY_TRACK, tc=tc, nodes=nodes)
    # N-B: every Nabla on the primary track must carry both tc= and nodes=.
    for args, eng in ((args_a, eng_a), (args_b, eng_b)):
        if eng.kind != "nabla":
            continue
        joined = " ".join(args)
        if f"tc={tc}" not in joined or f"nodes={nodes}" not in joined:
            raise RuntimeError(f"N-B: {eng.name} missing tc={tc} nodes={nodes}: {joined}")

    fmt = "epd" if ".epd" in book.name else "pgn"
    cfg = GSPRTConfig(
        elo0=elo0,
        elo1=elo1,
        alpha=alpha,
        beta=beta,
        elo_model=elo_model,
        max_games=rounds * 2,
    )

    cmd = [
        str(FASTCHESS),
        *args_a,
        *args_b,
        "-openings",
        f"file={book}",
        f"format={fmt}",
        f"order={opening_order}",
        "-srand",
        str(seed),
        "-rounds",
        str(rounds),
        "-games",
        "2",
        "-concurrency",
        str(concurrency),
        "-pgnout",
        f"file={pgn_path}",
        "append=false",
        "nodes=true",
        "-sprt",
        f"elo0={elo0}",
        f"elo1={elo1}",
        f"alpha={alpha}",
        f"beta={beta}",
        f"model={elo_model}",
        "-log",
        f"file={log_path}",
        "level=info",
        "compress=false",
        "realtime=false",
        "engine=true",
    ]

    print(
        f"[harness] {tag}: {eng_a.name} vs {eng_b.name} track={PRIMARY_TRACK} "
        f"tc={tc} nodes={nodes} rounds={rounds} games=2 order={opening_order} "
        f"sprt=[{elo0},{elo1}] model={elo_model} α={alpha} β={beta} label={label} "
        f"LLR_bounds=[{cfg.lower_bound:.4f},{cfg.upper_bound:.4f}]",
        flush=True,
    )
    t0 = time.perf_counter()
    env = {**__import__("os").environ, "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=str(out_dir))
    elapsed = time.perf_counter() - t0
    stdout = proc.stdout + "\n" + proc.stderr
    (out_dir / f"{tag}.stdout.txt").write_text(stdout, encoding="utf-8")
    if proc.returncode != 0 and "Games:" not in stdout:
        raise RuntimeError(f"fastchess failed ({proc.returncode}):\n{stdout[-1500:]}")

    summary = parse_fastchess_summary(stdout)
    gsprt = GSPRT(config=cfg)
    gsprt.ptnml = list(summary["ptnml"])
    gsprt.wins, gsprt.losses, gsprt.draws = summary["wins"], summary["losses"], summary["draws"]
    gsprt.recompute()
    gsprt_sum = gsprt.summary()
    gsprt_sum["label"] = label
    gsprt_sum["llr_bounds"] = [cfg.lower_bound, cfg.upper_bound]
    gsprt_sum["confirmatory"] = confirmatory

    # Truncation fallback note for H5
    if confirmatory and gsprt.decision.value == "continue" and summary["games"] >= rounds * 2 - 1:
        gsprt_sum["stopped_reason"] = "truncate_" + H5_SPRT["truncation"]["fallback"]
        gsprt_sum["fallback"] = H5_SPRT["truncation"]["fallback_detail"]
    else:
        gsprt_sum["stopped_reason"] = "sprt_" + gsprt.decision.value

    llr_path.write_text(
        "\n".join(
            json.dumps({"line": ln.strip()})
            for ln in stdout.splitlines()
            if "LLR" in ln or "SPRT" in ln or "Ptnml" in ln
        )
        + "\n"
        + json.dumps({"final": gsprt_sum})
        + "\n",
        encoding="utf-8",
    )

    log_blob = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
    move_rows = build_per_move_log(log_blob, moves_path)
    records = records_from_move_log(move_rows)

    if pgn_path.exists():
        tag_pgn(
            pgn_path,
            param_hash=expected_param_hash,
            binary_hash=binary_hash,
            fc_version=fc_ver,
            book_hash=book_hash,
            track=PRIMARY_TRACK,
            elo_model=elo_model,
        )
    pgn_meta = compress_cull(pgn_path, "pgn") if pgn_path.exists() else {}
    log_meta = compress_cull(log_path, "log")
    moves_meta = compress_cull(moves_path, "moves_jsonl")

    from .structural import option_diff_allowed

    opt_fail = option_diff_allowed(eng_a.options, eng_b.options)
    # When only Param_* differ (A-vs-A' / tuned), each side has its own param_hash.
    allowed_hashes: set[str] | None = None
    if not opt_fail and eng_a.options != eng_b.options:
        allowed_hashes = {r.param_hash for r in records if r.param_hash} or {
            expected_param_hash
        }

    structural = check_structural(
        records,
        expected_level=level,
        expected_param_hash=expected_param_hash,
        baseline_binary_sha256=binary_hash,
        candidate_binary_sha256=binary_hash,
        baseline_options=eng_a.options,
        candidate_options=eng_b.options,
        allowed_param_hashes=allowed_hashes,
    )
    if opt_fail:
        structural.failures.extend(opt_fail)
        structural.passed = False

    replay = None
    if do_replay and move_rows:
        # N-B: confirmatory / primary validation requires ≥1k; short smoke may use fewer.
        min_pos = 1000 if confirmatory else min(1000, max(1, len(move_rows)))
        replay = replay_budget_check(move_rows, level=level, min_positions=min_pos)
        if not replay.get("ok"):
            structural.failures.append(f"replay_budget_check failed: {replay}")
            structural.passed = False
        structural.details["replay"] = replay

    exhausted = sum(1 for r in records if r.budget_exhausted)
    if exhausted:
        structural.failures.append(f"budget_exhausted on {exhausted} logged moves")
        structural.passed = False

    result = {
        "tag": tag,
        "track": PRIMARY_TRACK,
        "label": label,
        "confirmatory": confirmatory,
        "engine_a": eng_a.name,
        "engine_b": eng_b.name,
        "level": level,
        "tc": tc,
        "nodes": nodes,
        "book": book.name,
        "book_sha256": book_hash,
        "book_positions": n_book,
        "opening_order": opening_order,
        "seed": seed,
        "rounds": rounds,
        "games_per_round": 2,
        "threads": THREADS,
        "hash_mb": HASH_MB,
        "concurrency": concurrency,
        "adjudication": "none",
        "binary_sha256": binary_hash,
        "param_hash": expected_param_hash,
        "fastchess_version": fc_ver,
        "wall_s": round(elapsed, 2),
        "cmd": cmd,
        "gsprt": gsprt_sum,
        "fastchess": summary,
        "pgn": pgn_meta,
        "log": log_meta,
        "moves_log": moves_meta,
        "telemetry_moves": len(records),
        "budget_exhausted_moves": exhausted,
        "structural": structural.to_dict(),
        "replay": replay,
        "llr_log": str(llr_path),
    }
    (out_dir / f"{tag}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    res_mirror = pathlib.Path(__file__).resolve().parents[3] / "benchmarks" / "harness" / f"{tag}.json"
    res_mirror.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(
        f"  -> games={gsprt_sum['games']} W/L/D={gsprt_sum['wins']}/{gsprt_sum['losses']}/{gsprt_sum['draws']} "
        f"ptnml={gsprt_sum['ptnml']} elo={gsprt_sum['elo']} ci={gsprt_sum['elo_ci95']} "
        f"LLR={gsprt_sum['llr']} bounds={gsprt_sum['llr_bounds']} "
        f"decision={gsprt_sum['decision']} stop={gsprt_sum['stopped_reason']} "
        f"exhausted={exhausted} structural={'PASS' if structural.passed else 'FAIL'} "
        f"({elapsed:.1f}s)",
        flush=True,
    )
    return result
