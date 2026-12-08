#!/usr/bin/env python3
"""Nabla judging harness — A1-rev1 entry point.

Confirmatory + sigma: nodes-only (no tc). Do not auto-start sigma; PL triggers it.
"""

from __future__ import annotations

import argparse
import json
import math
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "benchmark"))

from harness.book import shuffle_epd_book, shuffle_pgn_book  # noqa: E402
from harness.config import (  # noqa: E402
    AVA_PRIME_BASE_MILLI,
    AVA_PRIME_PARAM,
    BASE_SEED,
    BOOK_8MOVES,
    BOOK_8MOVES_SHUF,
    BOOK_NOOB,
    BOOK_NOOB_SHUF,
    NABLA,
    PRIMARY_NODES,
    RES_DIR,
    SECOND_BOOK,
    nabla_engine,
)
from harness.match import run_match  # noqa: E402
from harness.registration import (  # noqa: E402
    AVA_PRIME_DIAGNOSTIC,
    AVA_PRIME_MAX_ROUNDS,
    AVA_PRIME_START,
    BOOK_8MOVES_N,
    BOOK_8MOVES_SHA256,
    BOOK_8MOVES_SHUFFLE_SEED,
    BOOK_NOOB_N,
    BOOK_NOOB_SHA256,
    BOOK_NOOB_SHUFFLE_SEED,
    EXPLORATORY_NELO_ROUNDS,
    EXPLORATORY_NELO_START,
    H5_SPRT,
    SIGMA_ROUNDS,
    SIGMA_START,
    load_h5_build,
    registration_manifest,
    require_h5_ready,
)
from harness.recompute_h5_p90 import recommend_rounds  # noqa: E402
from harness.sigma_pg import require_min_pairs, sigma_pg_from_ptnml  # noqa: E402


def _param_hash() -> str:
    out = subprocess.check_output([str(NABLA), "bench", "0"], text=True)
    for line in out.splitlines():
        if line.startswith("Parameter hash"):
            return line.split(":")[-1].strip()
    raise RuntimeError("param hash not found")


def _ensure_nabla() -> None:
    if not NABLA.exists():
        subprocess.check_call(["cargo", "build", "-p", "nabla-uci", "--release"], cwd=ROOT)


def _ensure_shuffles() -> None:
    if not BOOK_8MOVES_SHUF.exists():
        meta = shuffle_pgn_book(
            BOOK_8MOVES,
            BOOK_8MOVES_SHUF,
            BOOK_8MOVES_SHUFFLE_SEED,
            expected_n=BOOK_8MOVES_N,
            expected_sha256=BOOK_8MOVES_SHA256,
        )
        RES_DIR.mkdir(parents=True, exist_ok=True)
        (RES_DIR / "book_shuffle_meta_8moves.json").write_text(
            json.dumps(meta, indent=2), encoding="utf-8"
        )
    if not BOOK_NOOB_SHUF.exists():
        meta = shuffle_epd_book(
            BOOK_NOOB,
            BOOK_NOOB_SHUF,
            BOOK_NOOB_SHUFFLE_SEED,
            expected_n=BOOK_NOOB_N,
            expected_sha256=BOOK_NOOB_SHA256,
        )
        RES_DIR.mkdir(parents=True, exist_ok=True)
        (RES_DIR / "book_shuffle_meta_noob.json").write_text(
            json.dumps(meta, indent=2), encoding="utf-8"
        )


def cmd_provision(_: argparse.Namespace) -> None:
    subprocess.check_call([sys.executable, str(ROOT / "tools" / "benchmark" / "provision_linux.py")])


def cmd_test_gsprt(_: argparse.Namespace) -> None:
    raise SystemExit(
        subprocess.call([sys.executable, str(ROOT / "tools" / "benchmark" / "tests" / "test_gsprt.py")])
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
    which = args.book
    if which in ("8moves", "all"):
        if not BOOK_8MOVES.exists():
            raise SystemExit(f"missing {BOOK_8MOVES}")
        if BOOK_8MOVES_SHUF.exists() and not args.force:
            print(f"exists {BOOK_8MOVES_SHUF} (pass --force after deleting to re-shuffle)")
        else:
            if args.force and BOOK_8MOVES_SHUF.exists():
                BOOK_8MOVES_SHUF.unlink()
                meta_p = BOOK_8MOVES_SHUF.with_suffix(BOOK_8MOVES_SHUF.suffix + ".meta.json")
                meta_p.unlink(missing_ok=True)
            meta = shuffle_pgn_book(
                BOOK_8MOVES,
                BOOK_8MOVES_SHUF,
                BOOK_8MOVES_SHUFFLE_SEED,
                expected_n=BOOK_8MOVES_N,
                expected_sha256=BOOK_8MOVES_SHA256,
            )
            print(json.dumps(meta, indent=2))
            RES_DIR.mkdir(parents=True, exist_ok=True)
            (RES_DIR / "book_shuffle_meta_8moves.json").write_text(
                json.dumps(meta, indent=2), encoding="utf-8"
            )
    if which in ("noob", "all"):
        if not BOOK_NOOB.exists():
            raise SystemExit(f"missing {BOOK_NOOB}")
        if BOOK_NOOB_SHUF.exists() and not args.force:
            print(f"exists {BOOK_NOOB_SHUF} (pass --force after deleting to re-shuffle)")
        else:
            if args.force and BOOK_NOOB_SHUF.exists():
                BOOK_NOOB_SHUF.unlink()
                meta_p = BOOK_NOOB_SHUF.with_suffix(BOOK_NOOB_SHUF.suffix + ".meta.json")
                meta_p.unlink(missing_ok=True)
            meta = shuffle_epd_book(
                BOOK_NOOB,
                BOOK_NOOB_SHUF,
                BOOK_NOOB_SHUFFLE_SEED,
                expected_n=BOOK_NOOB_N,
                expected_sha256=BOOK_NOOB_SHA256,
            )
            print(json.dumps(meta, indent=2))
            RES_DIR.mkdir(parents=True, exist_ok=True)
            (RES_DIR / "book_shuffle_meta_noob.json").write_text(
                json.dumps(meta, indent=2), encoding="utf-8"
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


def cmd_validate_ava_prime(args: argparse.Namespace) -> None:
    _ensure_nabla()
    _ensure_shuffles()
    subprocess.check_call(
        [sys.executable, str(ROOT / "tools" / "benchmark" / "harness" / "check_book_disjoint.py")]
    )
    ph = _param_hash()
    lvl = args.level
    rounds = min(args.rounds, AVA_PRIME_MAX_ROUNDS)
    a = nabla_engine(f"Nabla-L{lvl}", lvl)
    b = nabla_engine(
        f"Nabla-L{lvl}-prime",
        lvl,
        extra_options={f"Param_{AVA_PRIME_PARAM}": args.perturb_milli},
    )
    r = run_match(
        tag=f"ava_prime_L{lvl}",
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
        expected_param_hash=ph,
        do_replay=True,
        nodes_only=True,
    )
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
    report = {
        "family": "outside_confirmatory",
        "pass": not fails,
        "failures": fails,
        "sigma_pg": sigma,
        "perturbation": {
            "param": AVA_PRIME_PARAM,
            "base_milli": AVA_PRIME_BASE_MILLI,
            "prime_milli": args.perturb_milli,
        },
        "book": SECOND_BOOK.name,
        "opening_start": AVA_PRIME_START,
        "gsprt": r["gsprt"],
        "structural": r["structural"]["passed"],
        "post_run_validator": r["post_run_validator"],
    }
    print(json.dumps(report, indent=2))
    (RES_DIR / f"validate_ava_prime_L{lvl}.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    if fails:
        raise SystemExit("A-vs-A′ diagnostic failed pass criteria")


def cmd_measure_sigma_pg(args: argparse.Namespace) -> None:
    """σ_pg@T=0 L1 on openings 34201–34700. PL triggers this after Evaluator sign-off."""
    _ensure_nabla()
    _ensure_shuffles()
    ph = _param_hash()
    lvl = args.level
    a = nabla_engine(f"Nabla-L{lvl}-A", lvl)
    b = nabla_engine(
        f"Nabla-L{lvl}-B",
        lvl,
        extra_options={f"Param_{AVA_PRIME_PARAM}": args.perturb_milli},
    )
    r = run_match(
        tag=f"sigma_pg_L{lvl}",
        eng_a=a,
        eng_b=b,
        level=lvl,
        book=BOOK_8MOVES_SHUF,
        seed=BASE_SEED + 200 + lvl,
        rounds=SIGMA_ROUNDS,
        elo0=-1000,
        elo1=1000,
        alpha=0.05,
        beta=0.05,
        elo_model="normalized",
        label="exploratory_sigma_pg",
        opening_order="sequential",
        opening_start_1based=SIGMA_START,
        slice_end=BOOK_8MOVES_N,
        confirmatory=False,
        expected_param_hash=ph,
        do_replay=False,
        nodes_only=True,
    )
    ptnml = r["gsprt"]["ptnml"]
    require_min_pairs(ptnml, 500)
    stats = sigma_pg_from_ptnml(ptnml)
    stats["opening_start_1based"] = SIGMA_START
    stats["rounds"] = SIGMA_ROUNDS
    stats["h5_p90_recommendation"] = recommend_rounds(stats["sigma_pg"])
    print(json.dumps(stats, indent=2))
    (RES_DIR / f"sigma_pg_L{lvl}.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")


def cmd_recompute_h5_p90(args: argparse.Namespace) -> None:
    sigma = args.sigma_pg
    if args.from_json:
        data = json.loads(args.from_json.read_text(encoding="utf-8"))
        sigma = float(data["sigma_pg"])
    if sigma is None:
        raise SystemExit("pass --sigma-pg or --from-json")
    out = recommend_rounds(sigma, args.current_rounds)
    print(json.dumps(out, indent=2))
    if out["must_raise"]:
        raise SystemExit(2)


def cmd_run_h5(args: argparse.Namespace) -> None:
    build = require_h5_ready()
    _ensure_nabla()
    _ensure_shuffles()
    h = H5_SPRT
    k = int(build.get("game_screened_builds_k") or 1)
    rounds = h["rounds"] if not args.rounds else args.rounds
    a = nabla_engine("Nabla-baseline-L1", 1)
    b = nabla_engine("Nabla-tuned-L1", 1)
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
        expected_param_hash=build["param_hash"],
        nodes=h["nodes"],
        do_replay=True,
        enforce_h5_cap=True,
        game_screened_builds_k=k,
        nodes_only=True,
    )
    print(json.dumps({"gsprt": r["gsprt"], "structural": r["structural"]["passed"]}, indent=2))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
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
    sp.add_argument("--perturb-milli", type=int, default=0)
    sp.set_defaults(func=cmd_validate_ava_prime)

    sp = sub.add_parser("measure-sigma-pg")
    sp.add_argument("--level", type=int, default=1)
    sp.add_argument("--perturb-milli", type=int, default=0)
    sp.set_defaults(func=cmd_measure_sigma_pg)

    sp = sub.add_parser("recompute-h5-p90")
    sp.add_argument("--sigma-pg", type=float, default=None)
    sp.add_argument("--from-json", type=pathlib.Path, default=None)
    sp.add_argument("--current-rounds", type=int, default=None)
    sp.set_defaults(func=cmd_recompute_h5_p90)

    sp = sub.add_parser("run-h5")
    sp.add_argument("--rounds", type=int, default=None)
    sp.set_defaults(func=cmd_run_h5)
    return p


def main() -> None:
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
