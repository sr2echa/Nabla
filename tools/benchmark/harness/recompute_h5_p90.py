#!/usr/bin/env python3
"""V3-N3: recompute H5 p90 length at a measured σ_pg; never lower -rounds.

Usage:
  python3 -m harness.recompute_h5_p90 --sigma-pg 0.25
  python3 -m harness.recompute_h5_p90 --from-json benchmarks/harness/sigma_pg_L1.json

Prints whether registered H5 ``-rounds`` must be raised to ceil(p90_games/2).
"""

from __future__ import annotations

import argparse
import json
import math
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "benchmark"))

from harness.registration import ALPHA_I, H5_MAX_ROUNDS, H5_SPRT  # noqa: E402

# Reference: Evaluator mc2.py H5 logistic [0,10] α=0.00625 β=0.05 at Exp0-like
# L1 gate σ_pg ≈ 0.45–0.50 → p90 games at true +5 ≈ 37.9k.
# Scale p90 ≈ k · σ_pg² (Wald / Brownian SPRT length ∝ variance).
_REF_SIGMA = 0.4546  # Exp0 L1-ish mid of quoted σ_pg band
_REF_P90_GAMES_TRUE_PLUS5 = 37_900


def p90_games_at_sigma(sigma_pg: float, *, true_elo: float = 5.0) -> float:
    if sigma_pg <= 0:
        raise ValueError("sigma_pg must be > 0")
    # Midpoint (+5) is the length-dominating case for H5 power planning.
    # Scale from the Evaluator MC reference; true_elo≠5 uses a crude 1/(δ²) factor
    # relative to the [0,10] gap midpoint.
    delta = abs(true_elo - (H5_SPRT["elo0"] + H5_SPRT["elo1"]) / 2.0) + 5.0
    # At true +5, delta term = 5; keep ref when true_elo=5.
    scale_elo = (5.0 / delta) ** 2
    return _REF_P90_GAMES_TRUE_PLUS5 * (sigma_pg / _REF_SIGMA) ** 2 * scale_elo


def recommend_rounds(sigma_pg: float, current_rounds: int | None = None) -> dict:
    """A1.3: raise H5 rounds to ceil(p90/2) only upward up to H5_MAX_ROUNDS.

    If ceil(p90/2) > 34200, stop and report to Project Lead (do not invade the
    σ_pg openings 34201–34700).
    """
    cur = current_rounds if current_rounds is not None else int(H5_SPRT["rounds"])
    p90 = p90_games_at_sigma(sigma_pg, true_elo=5.0)
    need = int(math.ceil(p90 / 2.0))
    exceeds_cap = need > H5_MAX_ROUNDS
    raise_to = None if exceeds_cap else max(cur, need)  # never lower; never past cap
    return {
        "sigma_pg": sigma_pg,
        "h5_alpha": ALPHA_I,
        "h5_elo0": H5_SPRT["elo0"],
        "h5_elo1": H5_SPRT["elo1"],
        "reference_sigma": _REF_SIGMA,
        "reference_p90_games_true_plus5": _REF_P90_GAMES_TRUE_PLUS5,
        "estimated_p90_games_true_plus5": round(p90, 1),
        "ceil_p90_over_2": need,
        "current_rounds": cur,
        "h5_hard_cap": H5_MAX_ROUNDS,
        "must_raise": (not exceeds_cap) and need > cur,
        "stop_and_report_to_pl": exceeds_cap,
        "recommended_rounds": raise_to,
        "note": (
            "A1.3: raise -rounds to ceil(p90/2) only upward, ≤34200. "
            "If ceil(p90/2)>34200: stop and report to Project Lead. "
            "σ_pg measured at T=0 on openings 34201–34700 (≥500 pairs)."
        ),
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sigma-pg", type=float, default=None)
    p.add_argument("--from-json", type=pathlib.Path, default=None)
    p.add_argument("--current-rounds", type=int, default=None)
    args = p.parse_args()
    sigma = args.sigma_pg
    if args.from_json:
        data = json.loads(args.from_json.read_text(encoding="utf-8"))
        sigma = float(data["sigma_pg"])
    if sigma is None:
        raise SystemExit("pass --sigma-pg or --from-json")
    out = recommend_rounds(sigma, args.current_rounds)
    print(json.dumps(out, indent=2))
    if out.get("stop_and_report_to_pl"):
        print(
            f"\nSTOP: ceil(p90/2)={out['ceil_p90_over_2']} > {out['h5_hard_cap']}. "
            "Report to Project Lead (A1.3); do not invade σ_pg openings 34201–34700.",
            file=sys.stderr,
        )
        raise SystemExit(3)
    if out["must_raise"]:
        print(
            f"\nACTION: raise H5 -rounds from {out['current_rounds']} to "
            f"{out['recommended_rounds']} (never lower; A1.3).",
            file=sys.stderr,
        )
        raise SystemExit(2)


if __name__ == "__main__":
    main()
