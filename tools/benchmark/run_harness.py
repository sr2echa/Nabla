#!/usr/bin/env python3
"""Nabla benchmark judging harness — single documented entry point.

Commands
--------
  provision          Linux provisioner (pinned binaries + SHA256 lockfile)
  test-gsprt         Unit-test GSPRT/pentanomial math vs fishtest values
  verify-telemetry   Bit-identity of bestmove with Telemetry on/off (16 FENs)
  calibrate-envelope Build per-Level baseline envelopes from a short match
  a-vs-a             A-vs-A GSPRT at Levels 0/1/2 (clock and/or fixed-node)
  show-config        Print anchors/controls configuration
  investigate        Write notes on Ordo draw-rate + SF 560 vs 580

Examples
--------
  python3 tools/benchmark/run_harness.py provision
  python3 tools/benchmark/run_harness.py test-gsprt
  python3 tools/benchmark/run_harness.py a-vs-a --levels 0,1,2 --modes clock,nodes
"""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "benchmark"))

from harness.config import (  # noqa: E402
    ART_DIR,
    BASE_SEED,
    BOOK_8MOVES,
    GSPRT_DEFAULTS,
    HASH_MB,
    MAX_GAMES,
    NABLA_FIXED_NODES,
    RES_DIR,
    TC_SHORT,
    THREADS,
    EngineConfig,
    all_anchor_controls,
    nabla_levels,
)
from harness.envelope import Envelope, EnvelopeTolerances, build_envelope, check_envelope  # noqa: E402
from harness.gsprt import GSPRT, GSPRTConfig, llr_logistic, llr_normalized  # noqa: E402
from harness.match import (  # noqa: E402
    run_fixed_match,
    run_gsprt_match,
    verify_telemetry_bit_identity,
)


def cmd_provision(_: argparse.Namespace) -> None:
    subprocess.check_call([sys.executable, str(ROOT / "tools" / "benchmark" / "provision_linux.py")])


def cmd_test_gsprt(_: argparse.Namespace) -> None:
    # Delegate to pytest-style script so CI can also invoke it directly.
    rc = subprocess.call([sys.executable, str(ROOT / "tools" / "benchmark" / "tests" / "test_gsprt.py")])
    if rc != 0:
        raise SystemExit(rc)


def cmd_verify_telemetry(args: argparse.Namespace) -> None:
    if not (ROOT / "target" / "release" / "nabla").exists():
        subprocess.check_call(["cargo", "build", "-p", "nabla-uci", "--release"], cwd=ROOT)
    results = []
    for lvl in args.levels:
        r = verify_telemetry_bit_identity(level=lvl)
        results.append(r)
        print(f"L{lvl}: bit_identical={r['bit_identical']} moves={r['moves_off']}")
        if not r["bit_identical"]:
            raise SystemExit(f"telemetry changed bestmove at Level {lvl}")
    out = RES_DIR / "telemetry_bit_identity.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"wrote {out}")


def cmd_show_config(_: argparse.Namespace) -> None:
    cfg = {
        "gsprt_defaults": GSPRT_DEFAULTS,
        "tc_short": TC_SHORT,
        "threads": THREADS,
        "hash_mb": HASH_MB,
        "max_games": MAX_GAMES,
        "base_seed": BASE_SEED,
        "nabla_fixed_nodes": NABLA_FIXED_NODES,
        "envelope_tolerances": EnvelopeTolerances().__dict__,
        "anchors_controls": {
            k: [e.__dict__ for e in v] for k, v in all_anchor_controls().items()
        },
    }
    print(json.dumps(cfg, indent=2, default=str))


def cmd_calibrate_envelope(args: argparse.Namespace) -> None:
    """Short fixed-round match to establish per-Level baseline envelopes."""
    ART_DIR.mkdir(parents=True, exist_ok=True)
    baselines = {}
    for lvl in args.levels:
        a = EngineConfig(
            name=f"Nabla-L{lvl}-A",
            kind="nabla",
            options={"Level": lvl, "Temperature": 0, "Telemetry": "true"},
        )
        b = EngineConfig(
            name=f"Nabla-L{lvl}-B",
            kind="nabla",
            options={"Level": lvl, "Temperature": 0, "Telemetry": "true"},
        )
        mode = args.mode
        kwargs = dict(
            tag=f"cal_L{lvl}_{mode}",
            eng_a=a,
            eng_b=b,
            mode=mode,
            level=lvl,
            book=BOOK_8MOVES,
            seed=BASE_SEED + 1000 + lvl,
            games=args.games,
        )
        if mode == "nodes":
            n = NABLA_FIXED_NODES[lvl]
            kwargs["nodes_a"] = n
            kwargs["nodes_b"] = n
        else:
            kwargs["tc"] = args.tc
        result = run_fixed_match(**kwargs)
        if not result.get("candidate_envelope"):
            raise SystemExit(f"calibration L{lvl} produced no telemetry envelope")
        baselines[str(lvl)] = result["candidate_envelope"]
        path = RES_DIR / "baselines" / f"envelope_L{lvl}_{mode}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result["candidate_envelope"], indent=2), encoding="utf-8")
        print(f"calibrated L{lvl} {mode}: {path}")
    summary = RES_DIR / "baselines" / f"envelopes_{args.mode}.json"
    summary.write_text(json.dumps(baselines, indent=2), encoding="utf-8")
    print(f"wrote {summary}")


def cmd_a_vs_a(args: argparse.Namespace) -> None:
    ART_DIR.mkdir(parents=True, exist_ok=True)
    RES_DIR.mkdir(parents=True, exist_ok=True)
    if not (ROOT / "target" / "release" / "nabla").exists():
        subprocess.check_call(["cargo", "build", "-p", "nabla-uci", "--release"], cwd=ROOT)

    # Resolve param hash from bench if not provided.
    param_hash = args.param_hash
    if not param_hash:
        out = subprocess.check_output(
            [str(ROOT / "target" / "release" / "nabla"), "bench", "0"],
            text=True,
        )
        for line in out.splitlines():
            if line.startswith("Parameter hash"):
                param_hash = line.split(":")[-1].strip()
    print(f"param_hash={param_hash}")

    modes = args.modes
    rows = []
    for lvl in args.levels:
        for mode in modes:
            # Load baseline if present; otherwise calibrate inline with 40 games.
            base_path = RES_DIR / "baselines" / f"envelope_L{lvl}_{mode}.json"
            if not base_path.exists():
                print(f"[a-vs-a] no baseline at {base_path}; calibrating ({args.cal_games}g)…")
                cal_args = argparse.Namespace(
                    levels=[lvl],
                    mode=mode,
                    games=args.cal_games,
                    tc=args.tc,
                    param_hash=param_hash,
                )
                cmd_calibrate_envelope(cal_args)
            baseline = json.loads(base_path.read_text(encoding="utf-8"))

            a = EngineConfig(
                name=f"Nabla-L{lvl}-A",
                kind="nabla",
                options={"Level": lvl, "Temperature": 0, "Telemetry": "true"},
            )
            b = EngineConfig(
                name=f"Nabla-L{lvl}-B",
                kind="nabla",
                options={"Level": lvl, "Temperature": 0, "Telemetry": "true"},
            )
            cfg = GSPRTConfig(
                elo0=args.elo0,
                elo1=args.elo1,
                alpha=args.alpha,
                beta=args.beta,
                max_games=args.max_games,
            )
            kwargs = dict(
                tag=f"ava_L{lvl}_{mode}",
                eng_a=a,
                eng_b=b,
                mode=mode,
                level=lvl,
                book=BOOK_8MOVES,
                seed=BASE_SEED + lvl * 10 + (0 if mode == "clock" else 1),
                max_games=args.max_games,
                gsprt_cfg=cfg,
                expected_param_hash=param_hash,
                baseline_envelope=baseline,
            )
            if mode == "nodes":
                n = NABLA_FIXED_NODES[lvl]
                kwargs["nodes_a"] = n
                kwargs["nodes_b"] = n
            else:
                kwargs["tc"] = args.tc
            t0 = time.perf_counter()
            try:
                result = run_gsprt_match(**kwargs)
            except Exception as exc:  # noqa: BLE001
                result = {
                    "tag": f"ava_L{lvl}_{mode}",
                    "error": str(exc),
                    "gsprt": {"decision": "error", "games": 0, "llr": None},
                    "envelope": {"passed": False, "failures": [str(exc)]},
                }
                print(f"  !! {exc}", flush=True)
            result["wall_s_total"] = round(time.perf_counter() - t0, 2)
            rows.append(result)
            (RES_DIR / f"ava_L{lvl}_{mode}.json").write_text(
                json.dumps(result, indent=2), encoding="utf-8"
            )

    table = []
    for r in rows:
        g = r.get("gsprt") or {}
        env = r.get("envelope") or {}
        table.append(
            {
                "tag": r.get("tag"),
                "mode": r.get("mode"),
                "games": g.get("games"),
                "WLD": f"{g.get('wins')}-{g.get('losses')}-{g.get('draws')}",
                "ptnml": g.get("ptnml"),
                "elo": g.get("elo"),
                "elo_ci95": g.get("elo_ci95"),
                "llr": g.get("llr"),
                "decision": g.get("decision"),
                "envelope_pass": env.get("passed"),
                "error": r.get("error"),
            }
        )
    summary = {
        "param_hash": param_hash,
        "tc": args.tc,
        "fixed_nodes": NABLA_FIXED_NODES,
        "gsprt": {
            "elo0": args.elo0,
            "elo1": args.elo1,
            "alpha": args.alpha,
            "beta": args.beta,
            "max_games": args.max_games,
        },
        "envelope_tolerances": EnvelopeTolerances().__dict__,
        "seed_base": BASE_SEED,
        "rows": table,
        "raw": rows,
    }
    out = RES_DIR / "a_vs_a_summary.json"
    out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\n=== A-vs-A summary ===")
    print(json.dumps(table, indent=2))
    print(f"wrote {out}")


def cmd_investigate(_: argparse.Namespace) -> None:
    """Document Ordo 50% draw-rate and SF 560 vs 580 discrepancy."""
    # Authoritative write lives in docs/research/harness-investigations.md;
    # re-copy from the template below so the command stays self-contained.
    report = ROOT / "docs" / "research" / "harness-investigations.md"
    exp2 = ROOT / "benchmarks" / "results" / "exp2_elo_pool.json"
    ordo = ROOT / "benchmarks" / "results" / "ordo_report.txt"
    sf_rounds = [50, 50, 50, 30, 50, 30, 30]
    sf_games = sum(sf_rounds) * 2
    text = f"""# Harness investigations (bench/harness-v1)

## (a) Ordo `Draw rate (equal opponents) = 50.00 % +/- 0.00`

Source line: [`benchmarks/results/ordo_report.txt`](../../benchmarks/results/ordo_report.txt) L20.

Ordo was invoked as:

```text
ordo -q -W -M -p exp2_pool_all.pgn -m anchors.csv -s 1000 -c ordo_ratings.csv -o ordo_report.txt
```

(`tools/benchmark/run_suite.py`, Exp 2).

**Root cause (confirmed against Ordo 1.0 `-h`):**

| Switch | Meaning |
| --- | --- |
| `-d <value>` | Draw rate value % (**default = 50.0**) |
| `-k <value>` | Draw rate uncertainty % (**default = 0.0**) |
| `-D` | **Automatically adjust** (estimate) the draw rate |
| `-W` | Automatically adjust white advantage |
| `-M` | Force maximum-likelihood estimation for ratings |

Exp 2 passed **`-W -M` but not `-D`**. Therefore the equal-opponent draw rate
stayed at Ordo's prior of **50.0% with uncertainty 0.0%**, which prints exactly
`50.00 % +/- 0.00`. Meanwhile `-W` did estimate white advantage
(`10.11 +/- 4.53`). This is **not** evidence that half of equal-strength games
drew; it is the unestimated default. A follow-up fit should add `-D`.

## (b) Stockfish anchor games: 560 (comment) vs 580 (report)

| Source | Value |
| --- | ---: |
| Comment in `run_suite.py` L493 | "560 games total" |
| Sum of SF pairing rounds × 2 | **{sf_games}** |
| `exp2_elo_pool.json` → `sf_games` | 580 |
| Report table header (§4.1) | "580 Stockfish Anchor Games" |
| Ordo `PLAYED` sum for SF-* | 60+160+200+160 = **580** |

Pairings (rounds → games):

| Pairing | Rounds | Games |
| --- | ---: | ---: |
| Nabla-L2 vs SF-1320 | 50 | 100 |
| Nabla-L2 vs SF-1500 | 50 | 100 |
| Nabla-L2 vs SF-1700 | 50 | 100 |
| Nabla-L1 vs SF-1320 | 30 | 60 |
| Maia-1500 vs SF-1500 | 50 | 100 |
| Maia-1900 vs SF-1700 | 30 | 60 |
| Maia-1900 vs SF-1900 | 30 | 60 |
| **Total** | **290** | **{sf_games}** |

**Explanation:** The report and the JSON counter are correct (**580**). The
inline comment is stale: 560 = 580 − 20, i.e. it matches the total if the final
`Maia-1900 vs SF-1900` pairing were 20 rounds (40 games) instead of 30 (60).
Likely the pairing was increased from 20→30 rounds without updating the
comment. No results file is wrong; only the comment is.

---

Generated by `python3 tools/benchmark/run_harness.py investigate`.
"""
    report.write_text(text, encoding="utf-8")
    print(f"wrote {report}")
    if exp2.exists():
        data = json.loads(exp2.read_text(encoding="utf-8"))
        print(f"exp2 sf_games field = {data.get('sf_games')}")
    if ordo.exists():
        for line in ordo.read_text(encoding="utf-8").splitlines():
            if "Draw rate" in line or "White advantage" in line:
                print(line.strip())


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("provision", help="Download/build pinned Linux binaries")
    sp.set_defaults(func=cmd_provision)

    sp = sub.add_parser("test-gsprt", help="Unit-test GSPRT math")
    sp.set_defaults(func=cmd_test_gsprt)

    sp = sub.add_parser("verify-telemetry", help="Telemetry on/off bit-identity")
    sp.add_argument("--levels", type=lambda s: [int(x) for x in s.split(",")], default=[0, 1, 2])
    sp.set_defaults(func=cmd_verify_telemetry)

    sp = sub.add_parser("show-config", help="Print anchors/controls JSON")
    sp.set_defaults(func=cmd_show_config)

    sp = sub.add_parser("calibrate-envelope", help="Build baseline envelopes")
    sp.add_argument("--levels", type=lambda s: [int(x) for x in s.split(",")], default=[0, 1, 2])
    sp.add_argument("--mode", choices=["clock", "nodes"], default="clock")
    sp.add_argument("--games", type=int, default=40)
    sp.add_argument("--tc", default=TC_SHORT)
    sp.add_argument("--param-hash", default=None)
    sp.set_defaults(func=cmd_calibrate_envelope)

    sp = sub.add_parser("a-vs-a", help="A-vs-A GSPRT validation")
    sp.add_argument("--levels", type=lambda s: [int(x) for x in s.split(",")], default=[0, 1, 2])
    sp.add_argument(
        "--modes",
        type=lambda s: s.split(","),
        default=["clock", "nodes"],
    )
    sp.add_argument("--tc", default=TC_SHORT)
    sp.add_argument("--max-games", type=int, default=MAX_GAMES)
    sp.add_argument("--cal-games", type=int, default=40)
    sp.add_argument("--elo0", type=float, default=GSPRT_DEFAULTS["elo0"])
    sp.add_argument("--elo1", type=float, default=GSPRT_DEFAULTS["elo1"])
    sp.add_argument("--alpha", type=float, default=GSPRT_DEFAULTS["alpha"])
    sp.add_argument("--beta", type=float, default=GSPRT_DEFAULTS["beta"])
    sp.add_argument("--param-hash", default=None)
    sp.set_defaults(func=cmd_a_vs_a)

    sp = sub.add_parser("investigate", help="Write Ordo/SF discrepancy notes")
    sp.set_defaults(func=cmd_investigate)

    return p


def main() -> None:
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
