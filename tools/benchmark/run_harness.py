#!/usr/bin/env python3
"""Nabla judging harness — A1-rev1 entry point.

Confirmatory + sigma: nodes-only (no tc). Do not auto-start sigma; PL triggers it.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import pathlib
import subprocess
import sys
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "benchmark"))

from harness.book import generate_locked_shuffles, load_shuffle_lock  # noqa: E402
from harness.config import (  # noqa: E402
    ART_DIR,
    BASE_SEED,
    BIN_DIR,
    BOOK_8MOVES_SHUF,
    BOOK_NOOB_SHUF,
    NABLA,
    PRIMARY_NODES,
    RES_DIR,
    RUN_DIR,
    SECOND_BOOK,
    nabla_engine,
    require_fastchess_183,
)
from harness.match import (  # noqa: E402
    BENCH_PHASE_ENV,
    PGN_EXPORT_DIR_ENV,
    atomic_write_text,
    ensure_pgn_export_ready,
    finalize_evidence,
    finalize_run_outcome,
    force_bench_phase_export,
    promote_invalid_to_usable_json,
    run_match,
)
from harness.registration import (  # noqa: E402
    AVA_PRIME_DIAGNOSTIC,
    AVA_PRIME_MAX_ROUNDS,
    AVA_PRIME_START,
    BOOK_8MOVES_N,
    BOOK_8MOVES_SHUF_SHA256,
    EXPLORATORY_NELO,
    EXPLORATORY_NELO_ROUNDS,
    EXPLORATORY_NELO_START,
    H5_SPRT,
    SIGMA_PG,
    SIGMA_ROUNDS,
    SIGMA_START,
    registration_manifest,
    require_h5_ready,
)
from harness.a2_allowlist import require_a2_allowlisted_perturbation  # noqa: E402
from harness.move_diff import measure_move_diff_frac  # noqa: E402
from harness.recompute_h5_p90 import recommend_rounds  # noqa: E402
from harness.sigma_pg import require_min_pairs, sigma_pg_from_ptnml, sigma_spread_ok  # noqa: E402
from harness.tuned import (  # noqa: E402
    discover_param_catalog,
    load_tuned_param_options,
    param_hash_for_options,
    validate_param_milli,
)

# Only UNTRACKED files under these prefixes are ignored. Any modification,
# staging, or deletion of a tracked file — including under these dirs — is dirty.
_DIRTY_IGNORE_UNTRACKED_PREFIXES = (
    "benchmarks/harness/",
    "tools/bench-bin/",
    "target/",
)


def _param_hash() -> str:
    out = subprocess.check_output([str(NABLA), "bench", "0"], text=True)
    for line in out.splitlines():
        if line.startswith("Parameter hash"):
            return line.split(":")[-1].strip()
    raise RuntimeError("param hash not found")


def _git_head_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _harness_tree_dirty(*, before_run: bool = True) -> tuple[bool, list[str]]:
    """Dirty if any tracked file is modified/staged/deleted, anywhere.

    Untracked files under harness output / bench-bin / target may be ignored so
    local result JSON does not block σ/H5. Tracked edits under those dirs still
    count as dirty (Evaluator: book_shuffle_meta_*.json must trip the gate).
    """
    try:
        porcelain = subprocess.check_output(
            ["git", "status", "--porcelain", "-uall"], cwd=ROOT, text=True
        )
    except (OSError, subprocess.CalledProcessError):
        return True, ["<git status failed>"]
    dirty_paths: list[str] = []
    for line in porcelain.splitlines():
        if len(line) < 4:
            continue
        xy, rest = line[:2], line[3:].strip()
        if " -> " in rest:
            rest = rest.split(" -> ", 1)[1]
        path = rest
        untracked = xy == "??"
        if untracked and any(
            path.startswith(p) or path.startswith("./" + p)
            for p in _DIRTY_IGNORE_UNTRACKED_PREFIXES
        ):
            continue
        # Tracked change (M/A/D/R/C/U/… in either index or worktree) or
        # untracked outside the ignore prefixes.
        dirty_paths.append(f"{xy} {path}")
    return bool(dirty_paths), dirty_paths


def _harness_git_identity(*, expected_sha: str | None = None) -> dict:
    sha = _git_head_sha()
    dirty, dirty_paths = _harness_tree_dirty()
    pin = expected_sha or ""
    return {
        "harness_commit_sha": sha,
        "harness_tree_dirty": dirty,
        "harness_dirty_paths_sample": dirty_paths[:20],
        "harness_commit_expected_pin": pin,
        "harness_commit_matches_pin": bool(pin) and (sha == pin) and not dirty,
    }


def _require_clean_pinned_tree(expected_sha: str | None) -> dict:
    """σ/H5/A′ gate: require --expected-harness-sha == HEAD and a clean tree."""
    if not expected_sha:
        raise SystemExit(
            "σ/H5/A′ require --expected-harness-sha <git SHA> matching git rev-parse HEAD"
        )
    ident = _harness_git_identity(expected_sha=expected_sha)
    if ident["harness_tree_dirty"]:
        raise SystemExit(
            "σ/H5/A′ refuse dirty worktree "
            f"(sample={ident['harness_dirty_paths_sample']})"
        )
    if ident["harness_commit_sha"] != expected_sha:
        raise SystemExit(
            f"--expected-harness-sha {expected_sha} != HEAD {ident['harness_commit_sha']}"
        )
    return ident


def _load_tuned_validated(path: pathlib.Path) -> dict[str, int]:
    _ensure_nabla()
    catalog = discover_param_catalog(nabla_bin=NABLA, require_live_uci=True)
    return load_tuned_param_options(
        path, catalog=catalog, nabla_bin=NABLA, require_live_uci=True
    )


def _ensure_nabla() -> None:
    if not NABLA.exists():
        subprocess.check_call(["cargo", "build", "-p", "nabla-uci", "--release"], cwd=ROOT)


def _ensure_shuffles() -> None:
    meta = generate_locked_shuffles(bin_dir=BIN_DIR, force=False, which="all")
    RES_DIR.mkdir(parents=True, exist_ok=True)
    (RES_DIR / "book_shuffle_generate.json").write_text(
        json.dumps(meta, indent=2), encoding="utf-8"
    )


def cmd_provision(_: argparse.Namespace) -> None:
    subprocess.check_call([sys.executable, str(ROOT / "tools" / "benchmark" / "provision_linux.py")])


def cmd_test_gsprt(_: argparse.Namespace) -> None:
    """Run the harness suite via pytest (literal summary line for evaluators)."""
    raise SystemExit(
        subprocess.call(
            [
                sys.executable,
                "-m",
                "pytest",
                str(ROOT / "tools" / "benchmark" / "tests" / "test_gsprt.py"),
                "-v",
                "--tb=line",
            ]
        )
    )


def cmd_verify_telemetry(args: argparse.Namespace) -> None:
    import re

    _ensure_nabla()

    def bit_id(level: int) -> dict:
        uci_src = ROOT / "crates" / "nabla-uci" / "src" / "main.rs"
        text = uci_src.read_text(encoding="utf-8")
        fens = re.findall(r'"([^"]+)"', text.split("const BENCH", 1)[1].split(";", 1)[0])

        def run(tel: bool) -> list[str]:
            p = subprocess.Popen(
                [str(NABLA)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
            )
            cmds = [
                "uci",
                f"setoption name Level value {level}",
                "setoption name Temperature value 0",
                f"setoption name Telemetry value {'true' if tel else 'false'}",
                "isready",
            ]
            for fen in fens:
                cmds += [f"position fen {fen}", f"go nodes {PRIMARY_NODES}"]
            cmds.append("quit")
            out, _ = p.communicate("\n".join(cmds) + "\n", timeout=180)
            return re.findall(r"^bestmove (\S+)", out, flags=re.M)

        off, on = run(False), run(True)
        return {"level": level, "bit_identical": off == on and len(off) == len(fens), "moves": off}

    results = [bit_id(l) for l in args.levels]
    for r in results:
        print(r)
        if not r["bit_identical"]:
            raise SystemExit(f"telemetry changed bestmove at L{r['level']}")
    RES_DIR.mkdir(parents=True, exist_ok=True)
    (RES_DIR / "telemetry_bit_identity.json").write_text(json.dumps(results, indent=2), encoding="utf-8")


def cmd_show_registration(_: argparse.Namespace) -> None:
    print(json.dumps(registration_manifest(), indent=2))


def cmd_shuffle_book(args: argparse.Namespace) -> None:
    meta = generate_locked_shuffles(bin_dir=BIN_DIR, force=args.force, which=args.book)
    print(json.dumps(meta, indent=2))
    RES_DIR.mkdir(parents=True, exist_ok=True)
    (RES_DIR / "book_shuffle_generate.json").write_text(
        json.dumps(meta, indent=2), encoding="utf-8"
    )
    for name, info in meta["books"].items():
        path = pathlib.Path(info["dest"])
        size = path.stat().st_size if path.exists() else info.get("bytes")
        print(
            f"{name}: sha256={info.get('book_sha256')} bytes={size} "
            f"verified_existing={info.get('verified_existing', False)}",
            file=sys.stderr,
        )


def cmd_check_book_disjoint(_: argparse.Namespace) -> None:
    raise SystemExit(
        subprocess.call(
            [sys.executable, str(ROOT / "tools" / "benchmark" / "harness" / "check_book_disjoint.py")]
        )
    )


def cmd_validate_determinism(args: argparse.Namespace) -> None:
    _ensure_nabla()
    _ensure_shuffles()
    ph = _param_hash()
    rows = []
    for lvl in args.levels:
        a = nabla_engine(f"Nabla-L{lvl}-A", lvl)
        b = nabla_engine(f"Nabla-L{lvl}-B", lvl)
        r = run_match(
            tag=f"det_L{lvl}",
            eng_a=a,
            eng_b=b,
            level=lvl,
            book=BOOK_8MOVES_SHUF,
            seed=BASE_SEED + lvl,
            rounds=args.rounds,
            elo0=-1000,
            elo1=1000,
            alpha=0.05,
            beta=0.05,
            elo_model="normalized",
            label="exploratory_determinism",
            opening_order="sequential",
            opening_start_1based=1,
            slice_end=BOOK_8MOVES_N,
            confirmatory=False,
            expected_param_hash=ph,
            do_replay=args.rounds * 2 >= 20,
            nodes_only=True,
            # Identical engines: must explicitly disable divergence requirement.
            require_param_hash_divergence=False,
            # Determinism may opt out of the fastchess 1.8.3 gate explicitly.
            require_fastchess_183_gate=False,
        )
        g = r["gsprt"]
        pairs = sum(g["ptnml"])
        ok = pairs > 0 and g["ptnml"][2] == pairs
        rows.append({"level": lvl, "ok": ok, "gsprt": g, "structural": r["structural"]["passed"]})
        print(f"determinism L{lvl}: ok={ok} ptnml={g['ptnml']}")
    out = RES_DIR / "validate_determinism.json"
    out.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    if not all(x["ok"] and x["structural"] for x in rows):
        raise SystemExit("determinism check failed")
    print(f"wrote {out}")


def _write_sigma_invalid(reason: str, *, extra: dict | None = None) -> None:
    """Write INVALID σ under RUN_DIR + artifacts; supersede any older usable (N1)."""
    payload = {
        "usable": False,
        "stand_in": False,
        "not_for_N": True,
        "invalid": True,
        "invalid_reason": reason,
        **(extra or {}),
    }
    body = json.dumps(payload, indent=2) + "\n"
    superseded = finalize_run_outcome(
        "sigma_pg_L1",
        RUN_DIR,
        ART_DIR / "sigma_pg_L1",
        usable=False,
        body=body,
    )
    payload["superseded_usable_outputs"] = superseded
    # Rewrite with superseded list included.
    body = json.dumps(payload, indent=2) + "\n"
    (RUN_DIR / "sigma_pg_L1.INVALID.json").write_text(body, encoding="utf-8")
    (ART_DIR / "sigma_pg_L1" / "sigma_pg_L1.INVALID.json").write_text(
        body, encoding="utf-8"
    )
    print(json.dumps(payload, indent=2))


def _write_sigma_usable(stats: dict) -> None:
    body = json.dumps(stats, indent=2) + "\n"
    finalize_run_outcome(
        "sigma_pg_L1",
        RUN_DIR,
        ART_DIR / "sigma_pg_L1",
        usable=True,
        body=body,
    )


def cmd_validate_ava_prime(args: argparse.Namespace) -> None:
    """A-vs-A′ (Amendment A2): --param/--perturb-milli must match pinned a2_result.json.

    Only the committed A2 selection (knob, delta_milli, sign, candidate_milli) is
    accepted — not arbitrary Δ. Requires --expected-harness-sha, a clean tree,
    and --min-move-diff-frac (no default). The move-diff gate is an
    active-perturbation check on the same 1,500 A2 pre-check positions.
    SHA-mismatch override is forbidden (no CLI flag).
    """
    _ensure_nabla()
    if getattr(args, "min_move_diff_frac", None) is None:
        raise SystemExit(
            "validate-ava-prime requires --min-move-diff-frac FLOAT (no default; PL sets threshold)"
        )
    ident = _require_clean_pinned_tree(getattr(args, "expected_harness_sha", None))
    catalog = discover_param_catalog(nabla_bin=NABLA, require_live_uci=True)
    # Resolve knob name for catalog default before allowlist (pin + match + milli).
    sym_probe = (
        str(args.param)
        if str(args.param).startswith("Param_")
        else f"Param_{args.param}"
    )
    if sym_probe not in catalog:
        raise SystemExit(f"unknown --param {args.param!r}; must be a Nabla Param_* name")
    try:
        a2_sel = require_a2_allowlisted_perturbation(
            param=str(args.param),
            perturb_milli=int(args.perturb_milli),
            catalog_default_milli=int(catalog[sym_probe]["default"]),
        )
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc
    key = a2_sel["knob"]
    base_milli = catalog[key]["default"]
    prime_milli = base_milli + int(args.perturb_milli)
    validate_param_milli(key, prime_milli, catalog)
    _ensure_shuffles()
    subprocess.check_call(
        [sys.executable, str(ROOT / "tools" / "benchmark" / "harness" / "check_book_disjoint.py")]
    )
    try:
        fc_meta = require_fastchess_183(allow_sha_mismatch=False)
    except RuntimeError as exc:
        print(f"A′ refuse fastchess 1.8.3 SHA/version gate: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
    ph_base = _param_hash()
    ph_prime = param_hash_for_options({key: prime_milli}, nabla_bin=NABLA)
    lvl = args.level
    rounds = min(args.rounds, AVA_PRIME_MAX_ROUNDS)
    try:
        move_diff = measure_move_diff_frac(
            level=int(lvl),
            options_a=None,
            options_b={key: prime_milli},
            min_frac=float(args.min_move_diff_frac),
            gate=True,
            use_a2_precheck_set=True,
        )
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc
    a = nabla_engine(f"Nabla-L{lvl}", lvl)
    b = nabla_engine(
        f"Nabla-L{lvl}-prime",
        lvl,
        extra_options={key: prime_milli},
    )
    tag = f"ava_prime_L{lvl}"
    stem = f"validate_ava_prime_L{lvl}"
    # G-A: on any run_match exception, INVALID/supersede a prior pass:true report
    # before re-raising so a stale usable A′ never stays current.
    try:
        r = run_match(
            tag=tag,
            eng_a=a,
            eng_b=b,
            level=lvl,
            book=SECOND_BOOK,
            seed=BASE_SEED + 100 + lvl,
            rounds=rounds,
            elo0=0.0,
            elo1=5.0,
            alpha=0.05,
            beta=0.05,
            elo_model="normalized",
            label="diagnostic_ava_prime",
            opening_order="sequential",
            opening_start_1based=AVA_PRIME_START,
            slice_end=AVA_PRIME_MAX_ROUNDS,
            confirmatory=False,
            expected_param_hash=ph_base,
            expected_hashes_by_engine={a.name: ph_base, b.name: ph_prime},
            do_replay=True,
            replay_min_positions=1000,
            nodes_only=True,
            require_param_hash_divergence=True,
            require_fastchess_183_gate=True,
            allow_fastchess_sha_mismatch=False,
        )
    except Exception as exc:
        fail_body = json.dumps(
            {
                "family": "outside_confirmatory",
                "pass": False,
                "failures": [f"run_match_exception: {exc}"],
                "invalid": True,
                "usable": False,
                "not_for_N": True,
                **ident,
                **fc_meta,
                **move_diff,
            },
            indent=2,
        ) + "\n"
        finalize_run_outcome(stem, RUN_DIR, usable=False, body=fail_body)
        finalize_run_outcome(tag, RUN_DIR, usable=False, body=fail_body)
        raise
    sigma = sigma_pg_from_ptnml(r["gsprt"]["ptnml"])["sigma_pg"]
    occupied = sum(1 for c in r["gsprt"]["ptnml"] if c > 0)
    llr = r["gsprt"].get("llr")
    fails = []
    crit = AVA_PRIME_DIAGNOSTIC["pass_criteria"]
    if occupied < crit["min_occupied_ptnml_bins"]:
        fails.append(f"occupied_bins={occupied}")
    if not (sigma > crit["sigma_pg_gt"]):
        fails.append(f"sigma_pg={sigma}")
    if llr is None or not math.isfinite(llr):
        fails.append(f"llr={llr}")
    if not r.get("usable", True) or not r["structural"]["passed"]:
        fails.append("match_unusable_or_structural_fail")
    report = {
        "family": "outside_confirmatory",
        "pass": not fails,
        "failures": fails,
        "sigma_pg": sigma,
        "perturbation": {
            "param": key,
            "base_milli": base_milli,
            "prime_milli": prime_milli,
            "perturb_milli": int(args.perturb_milli),
            "a2_allowlist": {
                "knob": a2_sel["knob"],
                "delta_milli": a2_sel["delta_milli"],
                "sign": a2_sel["sign"],
                "candidate_milli": a2_sel["candidate_milli"],
                "source": a2_sel["source"],
            },
        },
        "book": SECOND_BOOK.name,
        "opening_start": AVA_PRIME_START,
        "gsprt": r["gsprt"],
        "structural": r["structural"]["passed"],
        "post_run_validator": r["post_run_validator"],
        **move_diff,
        **fc_meta,
        **ident,
    }
    print(json.dumps(report, indent=2))
    body = json.dumps(report, indent=2) + "\n"
    # Live report under RUN_DIR only (committed validate_ava_prime_L*.json are stand-ins).
    finalize_run_outcome(stem, RUN_DIR, usable=not fails, body=body)
    if fails:
        raise SystemExit("A-vs-A′ diagnostic failed pass criteria")


def cmd_measure_sigma_pg(args: argparse.Namespace) -> None:
    """σ_pg@T=0 L1: baseline vs REQUIRED tuned build; openings 34201–34700.

    PL triggers after Evaluator sign-off. No --perturb-milli stand-in.
    Spread checks run before any usable JSON is written.

    L6: the exact harness LLR at elo ±1000 is always NaN, so σ-shaped runs
    always take the non-finite SPRT-gate exemption. Acceptable for σ only;
    confirmatory/H5 refuses the sigma_pg label.
    """
    if getattr(args, "tuned", None) is None:
        raise SystemExit("measure-sigma-pg requires --tuned PATH (no default)")
    lvl = int(args.level)
    if lvl != 1:
        raise SystemExit(2)  # A1.3: Level 1 only — refuse, do not warn
    # N2: pin / gates BEFORE preflight INVALID so a bad env cannot supersede.
    ident = _require_clean_pinned_tree(getattr(args, "expected_harness_sha", None))
    try:
        fc_meta = require_fastchess_183(allow_sha_mismatch=False)
    except RuntimeError as exc:
        print(f"σ refuse fastchess 1.8.3 SHA/version gate: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
    # M2/M3: phase-3 export mandatory; pre-flight registered store path.
    # M1: preflight failure must not supersede/mutate a prior usable result —
    # exit non-zero without writing INVALID.
    force_bench_phase_export(3)
    try:
        ensure_pgn_export_ready(registered=True)
    except RuntimeError as exc:
        print(f"σ pgn export preflight failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    tuned_opts = _load_tuned_validated(args.tuned)
    _ensure_shuffles()
    subprocess.check_call(
        [sys.executable, str(ROOT / "tools" / "benchmark" / "harness" / "check_book_disjoint.py")]
    )
    ph_baseline = _param_hash()
    ph_tuned = param_hash_for_options(tuned_opts, nabla_bin=NABLA)
    # PL 10:26 — σ move-diff is record-only; never gate / refuse on the fraction.
    try:
        move_diff = measure_move_diff_frac(
            level=1,
            options_a=None,
            options_b=tuned_opts,
            min_frac=None,
            gate=False,
        )
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc
    if float(move_diff.get("move_diff_frac") or 0.0) == 0.0:
        print(
            "WARNING: σ move-diff pre-check fraction is 0 "
            f"(n={move_diff.get('move_diff_n')}/{move_diff.get('move_diff_sample_n')}); "
            "engines agreed on every sampled bestmove — record-only, not a refuse "
            "(PL 10:26).",
            file=sys.stderr,
            flush=True,
        )
    a = nabla_engine("Nabla-L1-baseline", 1)
    b = nabla_engine("Nabla-L1-tuned", 1, extra_options=tuned_opts)
    # Do not write summary JSON inside run_match: spread must run first.
    # G-B / F1: any exception (forfeit, structural abort, require_min_pairs, …)
    # must INVALID the live σ so an older usable file never stays current.
    try:
        r = run_match(
            tag="sigma_pg_L1",
            eng_a=a,
            eng_b=b,
            level=1,
            book=BOOK_8MOVES_SHUF,
            seed=BASE_SEED + 201,
            rounds=SIGMA_ROUNDS,
            elo0=-1000,
            elo1=1000,
            alpha=0.05,
            beta=0.05,
            elo_model="normalized",
            label="sigma_pg",
            opening_order="sequential",
            opening_start_1based=SIGMA_START,
            slice_end=BOOK_8MOVES_N,
            confirmatory=False,
            expected_param_hash=ph_baseline,
            expected_hashes_by_engine={a.name: ph_baseline, b.name: ph_tuned},
            do_replay=True,
            replay_min_positions=1000,
            nodes_only=True,
            nodes=PRIMARY_NODES,
            require_param_hash_divergence=True,
            require_fastchess_183_gate=True,
            allow_fastchess_sha_mismatch=False,
            write_summary_json=False,
            registered=True,
        )
        if not r.get("usable", True):
            _write_sigma_invalid(
                "sigma run unusable (structural/post-run fail)",
                extra={
                    **ident,
                    **fc_meta,
                    **move_diff,
                    "gsprt": r.get("gsprt"),
                    "pgn": r.get("pgn"),
                },
            )
            raise SystemExit(1)
        ptnml = r["gsprt"]["ptnml"]
        require_min_pairs(ptnml, int(SIGMA_PG["min_pairs"]))
        stats = sigma_pg_from_ptnml(ptnml)
        if not math.isfinite(float(stats["sigma_pg"])):
            _write_sigma_invalid(
                f"sigma_pg is not finite: {stats['sigma_pg']!r}",
                extra={
                    **ident,
                    **fc_meta,
                    **move_diff,
                    "ptnml": list(ptnml),
                    "pgn": r.get("pgn"),
                },
            )
            raise SystemExit(1)
        occupied = sum(1 for c in ptnml if c > 0)
        ok_spread, spread_reason = sigma_spread_ok(ptnml, sigma_pg=stats["sigma_pg"])
        if not ok_spread:
            _write_sigma_invalid(
                spread_reason,
                extra={
                    **ident,
                    **fc_meta,
                    **move_diff,
                    "ptnml": list(ptnml),
                    "sigma_pg": stats["sigma_pg"],
                    "occupied_ptnml_bins": occupied,
                    "pairs": stats.get("pairs"),
                    "pgn": r.get("pgn"),
                },
            )
            raise SystemExit(1)
        lock = load_shuffle_lock()["books"]["8moves_v3"]
        pgn_meta = r.get("pgn") or {}
        stats.update(
            {
                "usable": True,
                "stand_in": False,
                "not_for_N": False,
                "temperature": 0,
                "level": 1,
                "nodes_only": True,
                "nodes": PRIMARY_NODES,
                "opening_start_1based": SIGMA_START,
                "rounds": SIGMA_ROUNDS,
                "slice_end": BOOK_8MOVES_N,
                "slice": {
                    "book": "8moves_v3.pgn.shuf",
                    "start_1based": SIGMA_START,
                    "rounds": SIGMA_ROUNDS,
                    "end_1based": BOOK_8MOVES_N,
                },
                "book_shuffled_sha256": r["book_sha256"],
                "book_shuffled_sha256_locked": lock["shuffled_sha256"],
                "book_shuffled_sha256_expected": BOOK_8MOVES_SHUF_SHA256,
                "binary_sha256": r["binary_sha256"],
                "tuned_path": str(args.tuned),
                "tuned_options": tuned_opts,
                "param_hash_baseline": ph_baseline,
                "param_hash_tuned": ph_tuned,
                "param_hash_by_engine": r.get("param_hash_by_engine"),
                "occupied_ptnml_bins": occupied,
                "h5_p90_recommendation": recommend_rounds(stats["sigma_pg"]),
                "pgn": pgn_meta,
                "pgn_export": pgn_meta.get("pgn_export"),
                "pgn_export_sha256": pgn_meta.get("pgn_export_sha256"),
                "pgn_export_bytes": pgn_meta.get("pgn_export_bytes"),
                "pgn_export_run_id": pgn_meta.get("pgn_export_run_id"),
                **move_diff,
                **ident,
                **fc_meta,
            }
        )
        print(json.dumps(stats, indent=2))
        _write_sigma_usable(stats)
    except SystemExit:
        raise
    except (RuntimeError, ValueError) as exc:
        _write_sigma_invalid(
            f"sigma post-match error: {exc}",
            extra={**ident, **fc_meta, **move_diff},
        )
        raise SystemExit(1) from exc
    except Exception as exc:
        _write_sigma_invalid(
            f"sigma run_match exception: {exc}",
            extra={**ident, **fc_meta, **move_diff},
        )
        raise


def cmd_recompute_h5_p90(args: argparse.Namespace) -> None:
    sigma = args.sigma_pg
    if args.from_json:
        # Same refusals as harness.recompute_h5_p90.load_sigma_from_json (N-R).
        from harness.recompute_h5_p90 import load_sigma_from_json

        sigma = load_sigma_from_json(pathlib.Path(args.from_json))
    if sigma is None:
        raise SystemExit("pass --sigma-pg or --from-json")
    try:
        if not math.isfinite(float(sigma)):
            raise ValueError(f"sigma_pg must be finite; got {sigma!r}")
        if float(sigma) <= 0:
            raise ValueError("sigma_pg must be > 0")
        out = recommend_rounds(float(sigma), args.current_rounds)
    except (ValueError, OverflowError) as exc:
        # Fail closed without a traceback on NaN/inf / bad σ.
        print(json.dumps({"invalid": True, "invalid_reason": str(exc)}, indent=2))
        raise SystemExit(1) from None
    print(json.dumps(out, indent=2))
    if out.get("stop_and_report_to_pl"):
        raise SystemExit(3)
    if out["must_raise"]:
        raise SystemExit(2)


def _write_h5_invalid(reason: str, *, extra: dict | None = None) -> None:
    """Write INVALID H5 under RUN_DIR + artifacts before non-zero exit (M3)."""
    payload = {
        "usable": False,
        "stand_in": False,
        "not_for_N": True,
        "invalid": True,
        "invalid_reason": reason,
        **(extra or {}),
    }
    body = json.dumps(payload, indent=2) + "\n"
    superseded = finalize_run_outcome(
        "h5_confirmatory",
        RUN_DIR,
        ART_DIR / "h5_confirmatory",
        usable=False,
        body=body,
    )
    payload["superseded_usable_outputs"] = superseded
    body = json.dumps(payload, indent=2) + "\n"
    (RUN_DIR / "h5_confirmatory.INVALID.json").write_text(body, encoding="utf-8")
    (ART_DIR / "h5_confirmatory" / "h5_confirmatory.INVALID.json").write_text(
        body, encoding="utf-8"
    )
    print(json.dumps(payload, indent=2))


def _append_h5_wrapper_exception(
    exc: BaseException, *, run_started_at: str | None = None
) -> bool:
    """L2/F4: if THIS run already wrote INVALID, keep it and append exception info.

    Matches ``run_started_at`` so a stale INVALID from an earlier run is not
    annotated — the caller writes a fresh record.

    Returns True when an existing INVALID was preserved (not overwritten).
    """
    existing = RUN_DIR / "h5_confirmatory.INVALID.json"
    if not existing.is_file():
        return False
    try:
        payload = json.loads(existing.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return False
    if not isinstance(payload, dict):
        return False
    # F4: require this-run identity before annotating.
    same_run = False
    if run_started_at is not None and payload.get("run_started_at") == run_started_at:
        same_run = True
    if not same_run:
        return False
    payload["wrapper_exception_type"] = type(exc).__name__
    payload["wrapper_exception_message"] = str(exc)
    body = json.dumps(payload, indent=2) + "\n"
    existing.write_text(body, encoding="utf-8")
    art = ART_DIR / "h5_confirmatory" / "h5_confirmatory.INVALID.json"
    art.parent.mkdir(parents=True, exist_ok=True)
    art.write_text(body, encoding="utf-8")
    print(json.dumps(payload, indent=2))
    return True


def cmd_run_h5(args: argparse.Namespace) -> None:
    if getattr(args, "tuned", None) is None:
        raise SystemExit("run-h5 requires --tuned PATH (no default)")
    # N2: pin / require_h5_ready BEFORE preflight INVALID so a bad env cannot
    # supersede a prior usable H5 result.
    ident = _require_clean_pinned_tree(getattr(args, "expected_harness_sha", None))
    try:
        fc_meta = require_fastchess_183(allow_sha_mismatch=False)
    except RuntimeError as exc:
        print(f"H5 refuse fastchess 1.8.3 SHA/version gate: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
    tuned_opts = _load_tuned_validated(args.tuned)
    build = require_h5_ready()
    # M2/M3: phase-3 export mandatory; pre-flight after readiness gates.
    # M1: preflight failure must not supersede/mutate a prior usable result.
    force_bench_phase_export(3)
    try:
        ensure_pgn_export_ready(registered=True)
    except RuntimeError as exc:
        print(f"H5 pgn export preflight failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    _ensure_shuffles()
    h = H5_SPRT
    k = int(build.get("game_screened_builds_k") or 1)
    rounds = h["rounds"] if not args.rounds else args.rounds
    ph_baseline = _param_hash()
    ph_tuned_declared = str(build["param_hash"]).strip()
    ph_tuned_computed = param_hash_for_options(tuned_opts, nabla_bin=NABLA)
    if ph_tuned_computed != ph_tuned_declared:
        raise SystemExit(
            f"H5 tuned hash mismatch: --tuned yields {ph_tuned_computed}, "
            f"h5_build.json param_hash={ph_tuned_declared}"
        )
    a = nabla_engine("Nabla-baseline-L1", 1)
    b = nabla_engine("Nabla-tuned-L1", 1, extra_options=tuned_opts)
    run_started_at = datetime.now(timezone.utc).isoformat()
    try:
        r = run_match(
            tag="h5_confirmatory",
            eng_a=a,
            eng_b=b,
            level=1,
            book=BOOK_8MOVES_SHUF,
            seed=BASE_SEED + 500,
            rounds=rounds,
            elo0=h["elo0"],
            elo1=h["elo1"],
            alpha=h["alpha"],
            beta=h["beta"],
            elo_model=h["elo_model"],
            label="confirmatory",
            opening_order="sequential",
            opening_start_1based=1,
            slice_end=h["opening_hard_cap"],
            confirmatory=True,
            expected_param_hash=ph_tuned_declared,
            expected_hashes_by_engine={a.name: ph_baseline, b.name: ph_tuned_declared},
            nodes=h["nodes"],
            do_replay=True,
            replay_min_positions=1000,
            enforce_h5_cap=True,
            game_screened_builds_k=k,
            nodes_only=True,
            require_param_hash_divergence=True,
            require_fastchess_183_gate=True,
            allow_fastchess_sha_mismatch=False,
            registered=True,
            run_started_at=run_started_at,
        )
    except Exception as exc:
        # L2/F4: annotate only when INVALID is from this run; else write fresh.
        if not _append_h5_wrapper_exception(exc, run_started_at=run_started_at):
            _write_h5_invalid(
                f"h5 export/validation exception: {type(exc).__name__}: {exc}",
                extra={
                    **ident,
                    **fc_meta,
                    "run_started_at": run_started_at,
                    "exception_type": type(exc).__name__,
                    "exception_message": str(exc),
                },
            )
        raise SystemExit(1) from exc
    print(
        json.dumps(
            {
                "usable": r.get("usable"),
                "gsprt": r["gsprt"],
                "structural": r["structural"]["passed"],
                "tuned_path": str(args.tuned),
                "pgn": r.get("pgn"),
                **ident,
                **fc_meta,
            },
            indent=2,
        )
    )


def cmd_run_exploratory_nelo(args: argparse.Namespace) -> None:
    """Exploratory nElo [0,5] α=β=0.05: Nabla-L1-tuned vs baseline (§9.5)."""
    if getattr(args, "tuned", None) is None:
        raise SystemExit("run-exploratory-nelo requires --tuned PATH (no default)")
    allow_sha = bool(getattr(args, "allow_fastchess_sha_mismatch", False))
    tuned_opts = _load_tuned_validated(args.tuned)
    _ensure_shuffles()
    ph_base = _param_hash()
    ph_tuned = param_hash_for_options(tuned_opts, nabla_bin=NABLA)
    e = EXPLORATORY_NELO
    lvl = int(args.level)
    rounds = int(args.rounds) if args.rounds else int(e["rounds"])
    a = nabla_engine(f"Nabla-L{lvl}-baseline", lvl)
    b = nabla_engine(f"Nabla-L{lvl}-tuned", lvl, extra_options=tuned_opts)
    r = run_match(
        tag=f"exploratory_nelo_L{lvl}",
        eng_a=a,
        eng_b=b,
        level=lvl,
        book=BOOK_NOOB_SHUF,
        seed=BASE_SEED + 700 + lvl,
        rounds=rounds,
        elo0=float(e["elo0"]),
        elo1=float(e["elo1"]),
        alpha=float(e["alpha"]),
        beta=float(e["beta"]),
        elo_model=e["elo_model"],
        label="exploratory_nelo",
        opening_order="sequential",
        opening_start_1based=EXPLORATORY_NELO_START,
        slice_end=EXPLORATORY_NELO_START + EXPLORATORY_NELO_ROUNDS - 1,
        confirmatory=False,
        expected_param_hash=ph_base,
        expected_hashes_by_engine={a.name: ph_base, b.name: ph_tuned},
        do_replay=True,
        nodes_only=True,
        require_param_hash_divergence=True,
        require_fastchess_183_gate=True,
        allow_fastchess_sha_mismatch=allow_sha,
    )
    fc_override = {
        "fastchess_sha_mismatch_override": bool(allow_sha),
    }
    print(
        json.dumps(
            {
                "usable": r.get("usable"),
                "gsprt": r["gsprt"],
                "tuned_path": str(args.tuned),
                **fc_override,
                **(r.get("fastchess") or {}),
                **_harness_git_identity(),
            },
            indent=2,
        )
    )


def cmd_finalize_evidence(args: argparse.Namespace) -> None:
    """Phase (b): verify ``bench/evidence`` commit + store blob; recompute usable.

    Does not trust a caller-supplied blob sha — hashes come from git cat-file
    and a re-read of the store copy. ``ok`` is true only when ``usable`` is true.
    """
    path = pathlib.Path(args.result_json)
    if not path.is_file():
        raise SystemExit(f"finalize-evidence: result JSON not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit("finalize-evidence: result JSON must be an object")
    repo = pathlib.Path(args.repo)
    updated = finalize_evidence(
        data,
        repo=repo,
        run_id=str(args.run_id),
        branch_commit_sha=str(args.branch_commit_sha),
        remote=str(getattr(args, "remote", "origin") or "origin"),
    )
    body = json.dumps(updated, indent=2, sort_keys=True) + "\n"
    usable = bool(updated.get("usable"))
    if usable:
        out_path = promote_invalid_to_usable_json(path, body)
    else:
        # Stay INVALID: rewrite the INVALID path (or demote .json → .INVALID.json).
        if path.name.endswith(".INVALID.json"):
            out_path = path
            atomic_write_text(out_path, body)
        else:
            stem = path.name[: -len(".json")] if path.name.endswith(".json") else path.stem
            out_path = path.with_name(f"{stem}.INVALID.json")
            atomic_write_text(out_path, body)
            if path.is_file() and path != out_path:
                path.unlink()
    status = (
        (updated.get("pgn") or {}).get("evidence_status")
        if isinstance(updated.get("pgn"), dict)
        else None
    )
    print(
        json.dumps(
            {
                "ok": usable,
                "usable": usable,
                "evidence_status": status,
                "invalid": updated.get("invalid"),
                "invalid_reason": updated.get("invalid_reason"),
                "path": str(out_path),
            },
            indent=2,
            sort_keys=True,
        )
    )
    if not usable:
        raise SystemExit(1)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument(
        "--pgn-export-dir",
        type=pathlib.Path,
        default=None,
        help=(
            "directory for phase-3+ PGN .zst export "
            f"(env {PGN_EXPORT_DIR_ENV}; default store path)"
        ),
    )
    p.add_argument(
        "--bench-phase",
        type=int,
        default=None,
        help=f"protocol phase; ≥3 exports PGN .zst (env {BENCH_PHASE_ENV})",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("provision").set_defaults(func=cmd_provision)
    sub.add_parser("test-gsprt").set_defaults(func=cmd_test_gsprt)
    sp = sub.add_parser("verify-telemetry")
    sp.add_argument("--levels", type=lambda s: [int(x) for x in s.split(",")], default=[0, 1, 2])
    sp.set_defaults(func=cmd_verify_telemetry)
    sub.add_parser("show-registration").set_defaults(func=cmd_show_registration)

    sp = sub.add_parser("shuffle-book")
    sp.add_argument("--book", choices=["8moves", "noob", "all"], default="all")
    sp.add_argument(
        "--force",
        action="store_true",
        help="delete existing shuffled file then recreate (never edit in place)",
    )
    sp.set_defaults(func=cmd_shuffle_book)

    sub.add_parser("check-book-disjoint").set_defaults(func=cmd_check_book_disjoint)

    sp = sub.add_parser("validate-determinism")
    sp.add_argument("--levels", type=lambda s: [int(x) for x in s.split(",")], default=[0, 1, 2])
    sp.add_argument("--rounds", type=int, default=30)
    sp.set_defaults(func=cmd_validate_determinism)

    sp = sub.add_parser("validate-ava-prime")
    sp.add_argument("--level", type=int, default=1)
    sp.add_argument("--rounds", type=int, default=150)
    sp.add_argument(
        "--param",
        type=str,
        required=True,
        help="Param_* name; must match a2_result.json selected.knob exactly (Amendment A2)",
    )
    sp.add_argument(
        "--perturb-milli",
        type=int,
        required=True,
        help=(
            "signed milli Δ; must match a2_result.json selected "
            "(delta_milli, sign) exactly — not an arbitrary value"
        ),
    )
    sp.add_argument(
        "--min-move-diff-frac",
        type=float,
        required=True,
        help=(
            "active-perturbation check on the A2 1,500-position pre-check set "
            "(48,001–49,500); refuse if bestmove-diff fraction is below this "
            "(no default; A2 registers 0.02). NOT sensitivity evidence."
        ),
    )
    sp.add_argument(
        "--expected-harness-sha",
        type=str,
        required=True,
        help="must equal git rev-parse HEAD; refuse dirty tree (same as σ/H5)",
    )
    sp.set_defaults(func=cmd_validate_ava_prime)

    sp = sub.add_parser(
        "measure-sigma-pg",
        help="σ_pg at T=0 Level 1: baseline vs REQUIRED --tuned (A1.3)",
    )
    sp.add_argument("--level", type=int, default=1, help="A1.3: must be 1 (else exit 2)")
    sp.add_argument(
        "--tuned",
        type=pathlib.Path,
        required=True,
        help="path to tuned.uci or params JSON (REQUIRED; no default, no perturb)",
    )
    sp.add_argument(
        "--expected-harness-sha",
        type=str,
        required=True,
        help="must equal git rev-parse HEAD; refuse dirty tree",
    )
    sp.set_defaults(func=cmd_measure_sigma_pg)

    sp = sub.add_parser("recompute-h5-p90")
    sp.add_argument("--sigma-pg", type=float, default=None)
    sp.add_argument("--from-json", type=pathlib.Path, default=None)
    sp.add_argument("--current-rounds", type=int, default=None)
    sp.set_defaults(func=cmd_recompute_h5_p90)

    sp = sub.add_parser("run-h5", help="H5 confirmatory SPRT; requires --tuned")
    sp.add_argument("--rounds", type=int, default=None)
    sp.add_argument(
        "--tuned",
        type=pathlib.Path,
        required=True,
        help="path to tuned.uci or params JSON (REQUIRED; no default)",
    )
    sp.add_argument(
        "--expected-harness-sha",
        type=str,
        required=True,
        help="must equal git rev-parse HEAD; refuse dirty tree",
    )
    sp.set_defaults(func=cmd_run_h5)

    sp = sub.add_parser(
        "run-exploratory-nelo",
        help="exploratory nElo [0,5] α=β=0.05: tuned vs baseline on noob start=20001",
    )
    sp.add_argument("--level", type=int, default=1)
    sp.add_argument("--rounds", type=int, default=None)
    sp.add_argument(
        "--tuned",
        type=pathlib.Path,
        required=True,
        help="path to tuned.uci or params JSON (REQUIRED; Nabla-L*-tuned vs baseline)",
    )
    sp.add_argument(
        "--allow-fastchess-sha-mismatch",
        action="store_true",
        help=(
            "documented override for a different-platform fastchess 1.8.3 build "
            "(exploratory / smoke only); recorded in the result"
        ),
    )
    sp.set_defaults(func=cmd_run_exploratory_nelo)

    sp = sub.add_parser(
        "finalize-evidence",
        help=(
            "phase (b) dual-write: verify bench/evidence commit + store blob "
            "(hashes read from git/store; not trusted as input strings)"
        ),
    )
    sp.add_argument(
        "--result-json",
        type=pathlib.Path,
        required=True,
        help="path to the run result JSON written with evidence_status=PENDING",
    )
    sp.add_argument(
        "--repo",
        type=pathlib.Path,
        required=True,
        help="git repo that holds (or remotes) the bench/evidence branch",
    )
    sp.add_argument(
        "--run-id",
        type=str,
        required=True,
        help="run id; blob path is evidence/<run_id>/<run_id>.pgn.zst",
    )
    sp.add_argument(
        "--branch-commit-sha",
        type=str,
        required=True,
        help="git commit sha on bench/evidence that holds the blob",
    )
    sp.add_argument(
        "--remote",
        type=str,
        default="origin",
        help="git remote name used to confirm the commit was pushed (default: origin)",
    )
    sp.set_defaults(func=cmd_finalize_evidence)
    return p


def main() -> None:
    args = build_parser().parse_args()
    if getattr(args, "pgn_export_dir", None) is not None:
        os.environ[PGN_EXPORT_DIR_ENV] = str(args.pgn_export_dir)
    if getattr(args, "bench_phase", None) is not None:
        os.environ[BENCH_PHASE_ENV] = str(args.bench_phase)
    args.func(args)


if __name__ == "__main__":
    main()
