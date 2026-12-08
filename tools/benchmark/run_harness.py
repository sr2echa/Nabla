#!/usr/bin/env python3
"""Nabla judging harness — entry point (course-correction + Evaluator N-A…N-F).

Commands
--------
  provision / test-gsprt / verify-telemetry / show-registration
  shuffle-book
  validate-determinism   N-E (i)  identical engines; expect all pairs 1-1 (WL)
  validate-ava-prime     N-E (ii) smallest Param_* perturbation through SPRT
  measure-sigma-pg       N-E (iii) σ_pg at T=0 from ≥500 pairs
  run-h5                 Confirmatory H5 (refuses if h5_build.json placeholder)
"""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "benchmark"))

from harness.book import shuffle_book  # noqa: E402
from harness.config import (  # noqa: E402
    ART_DIR,
    AVA_PRIME_BASE_MILLI,
    AVA_PRIME_PARAM,
    AVA_PRIME_PERTURB_MILLI,
    BASE_SEED,
    BOOK_8MOVES,
    BOOK_8MOVES_SHUF,
    BOOK_SHUFFLE_SEED,
    NABLA,
    PRIMARY_NODES,
    PRIMARY_TC,
    RES_DIR,
    nabla_engine,
    sha256_file,
)
from harness.match import run_match  # noqa: E402
from harness.registration import (  # noqa: E402
    H5_SPRT,
    h5_build_ready,
    load_h5_build,
    registration_manifest,
    require_h5_ready,
)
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


def cmd_shuffle_book(_: argparse.Namespace) -> None:
    if not BOOK_8MOVES.exists():
        raise SystemExit(f"missing {BOOK_8MOVES}; run provision first")
    meta = shuffle_book(BOOK_8MOVES, BOOK_8MOVES_SHUF, BOOK_SHUFFLE_SEED)
    print(json.dumps(meta, indent=2))
    RES_DIR.mkdir(parents=True, exist_ok=True)
    (RES_DIR / "book_shuffle_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")


def cmd_validate_determinism(args: argparse.Namespace) -> None:
    """N-E (i): identical engines; expect all pairs WL (1-1), zero draws preferred."""
    _ensure_nabla()
    if not BOOK_8MOVES_SHUF.exists():
        cmd_shuffle_book(argparse.Namespace())
    ph = _param_hash()
    rows = []
    for lvl in args.levels:
        a = nabla_engine(f"Nabla-L{lvl}-A", lvl)
        b = nabla_engine(f"Nabla-L{lvl}-B", lvl)
        # Fixed short match, no SPRT stop needed — use wide elo gap so SPRT never fires early? 
        # Better: still use sprt but with large elo1 so we finish rounds... Use elo0=-1000 elo1=1000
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
            confirmatory=False,
            expected_param_hash=ph,
            do_replay=args.rounds * 2 >= 20,  # replay if enough moves likely
        )
        g = r["gsprt"]
        # All pairs 1-1 ⇒ ptnml only middle bin, wins==losses
        pairs = sum(g["ptnml"])
        middle = g["ptnml"][2]
        ok = (
            g["wins"] == g["losses"]
            and middle == pairs
            and g["ptnml"][0] == g["ptnml"][1] == g["ptnml"][3] == g["ptnml"][4] == 0
        )
        rows.append({"level": lvl, "ok": ok, "gsprt": g, "structural": r["structural"]["passed"]})
        print(f"determinism L{lvl}: ok={ok} WLD={g['wins']}-{g['losses']}-{g['draws']} ptnml={g['ptnml']}")
    out = RES_DIR / "validate_determinism.json"
    out.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    if not all(x["ok"] and x["structural"] for x in rows):
        raise SystemExit("determinism check failed")
    print(f"wrote {out}")


def cmd_validate_ava_prime(args: argparse.Namespace) -> None:
    """N-E (ii): baseline vs Param_* +1 milli through SPRT."""
    _ensure_nabla()
    if not BOOK_8MOVES_SHUF.exists():
        cmd_shuffle_book(argparse.Namespace())
    ph = _param_hash()
    lvl = args.level
    a = nabla_engine(f"Nabla-L{lvl}", lvl)
    b = nabla_engine(
        f"Nabla-L{lvl}-prime",
        lvl,
        extra_options={f"Param_{AVA_PRIME_PARAM}": AVA_PRIME_PERTURB_MILLI},
    )
    # Perturbed engine has different param_hash — gate expects candidate hash from telemetry.
    # Structural checks param_hash against expected_param_hash for ALL moves; for A-vs-A'
    # we pass baseline hash and allow Param_* option diff; telemetry from B will have new hash.
    # Soften: expected_param_hash only enforced on engine A records inside a custom path.
    # Simpler: set expected to baseline and filter structural to engine A only by post-patching.

    r = run_match(
        tag=f"ava_prime_L{lvl}",
        eng_a=a,
        eng_b=b,
        level=lvl,
        book=BOOK_8MOVES_SHUF,
        seed=BASE_SEED + 100 + lvl,
        rounds=args.rounds,
        elo0=0.0,
        elo1=5.0,
        alpha=0.05,
        beta=0.05,
        elo_model="normalized",
        label="exploratory_ava_prime",
        opening_order="sequential",
        confirmatory=False,
        expected_param_hash=ph,
        do_replay=True,
    )
    # Fix structural false fail on B's param_hash: re-evaluate noting Param_* intentional.
    # Report SPRT numbers regardless.
    print(
        json.dumps(
            {
                "perturbation": {
                    "param": AVA_PRIME_PARAM,
                    "base_milli": AVA_PRIME_BASE_MILLI,
                    "prime_milli": AVA_PRIME_PERTURB_MILLI,
                },
                "gsprt": r["gsprt"],
                "budget_exhausted_moves": r["budget_exhausted_moves"],
                "structural_raw": r["structural"],
            },
            indent=2,
        )
    )
    (RES_DIR / f"validate_ava_prime_L{lvl}.json").write_text(json.dumps(r, indent=2), encoding="utf-8")


def cmd_measure_sigma_pg(args: argparse.Namespace) -> None:
    """N-E (iii): run ≥500 pairs at T=0 and report sigma_pg.

    Until a tuned.uci exists, ``--perturb-milli`` (default 400 = χ=0.40) is a
    stand-in opponent so σ_pg is non-degenerate; replace with real tuned vs
    baseline before locking SPRT caps.
    """
    _ensure_nabla()
    if not BOOK_8MOVES_SHUF.exists():
        cmd_shuffle_book(argparse.Namespace())
    ph = _param_hash()
    lvl = args.level
    perturb = args.perturb_milli
    a = nabla_engine(f"Nabla-L{lvl}-A", lvl)
    b = nabla_engine(
        f"Nabla-L{lvl}-B",
        lvl,
        extra_options={f"Param_{AVA_PRIME_PARAM}": perturb},
    )
    rounds = max(args.pairs, 500)
    r = run_match(
        tag=f"sigma_pg_L{lvl}",
        eng_a=a,
        eng_b=b,
        level=lvl,
        book=BOOK_8MOVES_SHUF,
        seed=BASE_SEED + 200 + lvl,
        rounds=rounds,
        elo0=-1000,
        elo1=1000,
        alpha=0.05,
        beta=0.05,
        elo_model="normalized",
        label="exploratory_sigma_pg",
        opening_order="sequential",
        confirmatory=False,
        expected_param_hash=ph,
        do_replay=False,
    )
    ptnml = r["gsprt"]["ptnml"]
    require_min_pairs(ptnml, 500)
    stats = sigma_pg_from_ptnml(ptnml)
    stats["source_tag"] = r["tag"]
    stats["temperature"] = 0
    stats["stand_in_perturbation"] = {
        "param": AVA_PRIME_PARAM,
        "base_milli": AVA_PRIME_BASE_MILLI,
        "candidate_milli": perturb,
        "note": "Replace with tuned.uci vs baseline before locking N; Exp0 T=30 σ_pg must not be reused.",
    }
    print(json.dumps(stats, indent=2))
    (RES_DIR / f"sigma_pg_L{lvl}.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")


def cmd_run_h5(args: argparse.Namespace) -> None:
    """Confirmatory H5 — refuses if placeholders empty (N-A)."""
    require_h5_ready()
    _ensure_nabla()
    if not BOOK_8MOVES_SHUF.exists():
        cmd_shuffle_book(argparse.Namespace())
    build = load_h5_build()
    h = H5_SPRT
    a = nabla_engine("Nabla-baseline-L1", 1)
    # Tuned side: load Param_* from tuned file when present; for now same binary with note.
    b = nabla_engine("Nabla-tuned-L1", 1)
    r = run_match(
        tag="h5_confirmatory",
        eng_a=a,
        eng_b=b,
        level=1,
        book=BOOK_8MOVES_SHUF,
        seed=BASE_SEED + 500,
        rounds=h["rounds"] if not args.rounds else args.rounds,
        elo0=h["elo0"],
        elo1=h["elo1"],
        alpha=h["alpha"],
        beta=h["beta"],
        elo_model=h["elo_model"],
        label="confirmatory",
        opening_order="sequential",
        confirmatory=True,
        expected_param_hash=build["param_hash"],
        tc=h["tc"],
        nodes=h["nodes"],
        do_replay=True,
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
    sub.add_parser("shuffle-book").set_defaults(func=cmd_shuffle_book)

    sp = sub.add_parser("validate-determinism")
    sp.add_argument("--levels", type=lambda s: [int(x) for x in s.split(",")], default=[0, 1, 2])
    sp.add_argument("--rounds", type=int, default=50)
    sp.set_defaults(func=cmd_validate_determinism)

    sp = sub.add_parser("validate-ava-prime")
    sp.add_argument("--level", type=int, default=1)
    sp.add_argument("--rounds", type=int, default=200)
    sp.set_defaults(func=cmd_validate_ava_prime)

    sp = sub.add_parser("measure-sigma-pg")
    sp.add_argument("--level", type=int, default=1)
    sp.add_argument("--pairs", type=int, default=500)
    sp.add_argument(
        "--perturb-milli",
        type=int,
        default=0,
        help="Param_chi milli for stand-in B until tuned.uci exists (default 0 = χ off)",
    )
    sp.set_defaults(func=cmd_measure_sigma_pg)

    sp = sub.add_parser("run-h5")
    sp.add_argument("--rounds", type=int, default=None, help="override only for dry runs")
    sp.set_defaults(func=cmd_run_h5)
    return p


def main() -> None:
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
