#!/usr/bin/env python3
"""V3-N3 / PL A3.2: recompute H5 rounds from measured σ_pg; never lower -rounds.

Usage:
  python3 -m harness.recompute_h5_p90 --sigma-pg 0.25
  python3 -m harness.recompute_h5_p90 --from-json benchmarks/harness/runs/sigma_pg_L1.json

A3.2 anchor (P-10, R=100k, true +5, H5 logistic [0,10], α=0.00625, β=0.05,
20k cap): L1 p90 = 39,652 games = 19,826 rounds at σ_pg = 0.5025.

  corrected_p90_rounds(σ) = 19826 · (σ / 0.5025)²
  margined_rounds(σ) = min(34200, max(20000, ceil(1.10 · corrected_p90_rounds(σ))))

Stop/report to PL if σ_pg ≥ 0.65 or corrected_p90_rounds > 34,200.
Error (non-zero) if σ_pg ≤ 0.

``--from-json`` refusals (N-R): canonical live name under resolved RUN_DIR or
artifacts/sigma_pg_L1/ only; reject superseded / INVALID / stand-in /
tracked-stale / usable!=true / sigma_pg≤0.
"""

from __future__ import annotations

import argparse
import json
import math
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "benchmark"))

import harness.config as cfg  # noqa: E402
from harness.match import path_is_git_tracked  # noqa: E402
from harness.registration import ALPHA_I, H5_MAX_ROUNDS, H5_SPRT  # noqa: E402

# PL A3.2 / P-10 L1 anchor (logistic H5 [0,10], α=0.00625, β=0.05, true +5).
_REF_SIGMA = 0.5025
_REF_P90_GAMES_TRUE_PLUS5 = 39_652  # = 2 × 19_826 rounds
_REF_P90_ROUNDS_TRUE_PLUS5 = 19_826
_MARGIN = 1.10
_H5_MIN_ROUNDS = 20_000
_SIGMA_STOP = 0.65  # stop/report if σ_pg ≥ this

_CANONICAL_SIGMA_JSON_NAMES = frozenset({"sigma_pg_L1.json"})


def corrected_p90_rounds(sigma_pg: float) -> float:
    """Scale the P-10 L1 p90 rounds by (σ / σ_ref)²."""
    if not math.isfinite(float(sigma_pg)):
        raise ValueError(f"sigma_pg must be finite; got {sigma_pg!r}")
    if sigma_pg <= 0:
        raise ValueError("sigma_pg must be > 0")
    return _REF_P90_ROUNDS_TRUE_PLUS5 * (sigma_pg / _REF_SIGMA) ** 2


def p90_games_at_sigma(sigma_pg: float, *, true_elo: float = 5.0) -> float:
    """Games at p90 for true +5 (2 × corrected rounds). ``true_elo`` kept for API."""
    del true_elo  # midpoint +5 is the A3.2 anchor case
    return 2.0 * corrected_p90_rounds(sigma_pg)


def recommend_rounds(sigma_pg: float, current_rounds: int | None = None) -> dict:
    """A3.2: margined rounds with 20k floor / 34.2k cap; never lower -rounds.

    Stop and report to Project Lead if σ_pg ≥ 0.65 or corrected_p90_rounds > 34200.
    """
    if not math.isfinite(float(sigma_pg)):
        raise ValueError(f"sigma_pg must be finite; got {sigma_pg!r}")
    if float(sigma_pg) <= 0:
        raise ValueError("sigma_pg must be > 0")
    cur = current_rounds if current_rounds is not None else int(H5_SPRT["rounds"])
    corr = corrected_p90_rounds(float(sigma_pg))
    margined = int(math.ceil(_MARGIN * corr))
    clamped = min(H5_MAX_ROUNDS, max(_H5_MIN_ROUNDS, margined))
    exceeds_cap = corr > H5_MAX_ROUNDS
    sigma_stop = float(sigma_pg) >= _SIGMA_STOP
    stop = exceeds_cap or sigma_stop
    # Never lower registered rounds; when stopping, do not recommend a raise.
    if stop:
        recommended = None
        must_raise = False
    else:
        recommended = max(cur, clamped)  # never lower
        must_raise = recommended > cur
    return {
        "sigma_pg": float(sigma_pg),
        "h5_alpha": ALPHA_I,
        "h5_elo0": H5_SPRT["elo0"],
        "h5_elo1": H5_SPRT["elo1"],
        "anchor_sigma_pg": _REF_SIGMA,
        "anchor_p90_games_true_plus5": _REF_P90_GAMES_TRUE_PLUS5,
        "anchor_p90_rounds_true_plus5": _REF_P90_ROUNDS_TRUE_PLUS5,
        "anchor_margin": _MARGIN,
        "anchor_note": (
            "PL A3.2 / P-10: L1 p90=39652 games (19826 rounds) at σ_pg=0.5025 "
            "(R=100k, true +5, H5 logistic [0,10], α=0.00625, β=0.05, 20k cap)"
        ),
        "corrected_p90_rounds": round(corr, 1),
        "margined_rounds": margined,
        "recommended_rounds": recommended,
        "current_rounds": cur,
        "h5_min_rounds": _H5_MIN_ROUNDS,
        "h5_hard_cap": H5_MAX_ROUNDS,
        "sigma_stop_threshold": _SIGMA_STOP,
        "must_raise": must_raise,
        "stop_and_report_to_pl": stop,
        "stop_reason": (
            ("sigma_pg>=0.65" if sigma_stop else None)
            or ("corrected_p90_rounds>34200" if exceeds_cap else None)
        ),
        # Back-compat fields for older readers / σ JSON embedding.
        "reference_sigma": _REF_SIGMA,
        "reference_p90_games_true_plus5": _REF_P90_GAMES_TRUE_PLUS5,
        "estimated_p90_games_true_plus5": round(2.0 * corr, 1),
        "ceil_p90_over_2": int(math.ceil(corr)),
        "note": (
            "A3.2: rounds=min(34200, max(20000, ceil(1.10·corrected_p90_rounds))); "
            "never lower. Stop/report if σ_pg≥0.65 or corrected_p90_rounds>34200."
        ),
    }


def _allowed_from_json_dirs() -> set[pathlib.Path]:
    """Read live dirs dynamically so tests can monkeypatch cfg.RUN_DIR/ART_DIR."""
    return {
        pathlib.Path(cfg.RUN_DIR).resolve(),
        (pathlib.Path(cfg.ART_DIR) / "sigma_pg_L1").resolve(),
    }


def load_sigma_from_json(path: pathlib.Path) -> float:
    """Load σ_pg from a canonical live JSON with the same refusals as run_harness."""
    name = path.name
    if "superseded-" in name:
        raise SystemExit(
            f"refusing --from-json: superseded artifact {name!r} (exit 1)"
        )
    if name not in _CANONICAL_SIGMA_JSON_NAMES:
        raise SystemExit(
            f"refusing --from-json: non-canonical name {name!r}; "
            f"expected one of {sorted(_CANONICAL_SIGMA_JSON_NAMES)} (exit 1)"
        )
    resolved = path.resolve()
    if resolved.parent not in _allowed_from_json_dirs():
        raise SystemExit(
            "refusing --from-json: path must live under the canonical "
            f"RUN_DIR ({cfg.RUN_DIR}) or artifacts/sigma_pg_L1/ after resolving "
            f"symlinks; got parent {resolved.parent} (exit 1)"
        )
    if path_is_git_tracked(resolved):
        raise SystemExit(
            "refusing --from-json: tracked stand-in / stale path "
            f"{resolved} (use live runs/ or artifacts/sigma_pg_L1/) (exit 1)"
        )
    data = json.loads(resolved.read_text(encoding="utf-8"))
    if "sigma_pg" not in data:
        raise SystemExit("refusing --from-json: missing sigma_pg field (exit 1)")
    if data.get("usable") is not True:
        raise SystemExit("refusing --from-json: usable!=true (exit 1)")
    if data.get("stand_in") or data.get("not_for_N"):
        raise SystemExit("refusing stand-in / not_for_N sigma JSON for N planning")
    if data.get("invalid"):
        raise SystemExit("refusing invalid / unusable sigma JSON for N planning")
    sigma = float(data["sigma_pg"])
    if sigma <= 0:
        raise SystemExit("refusing sigma_pg<=0 JSON for N planning")
    return sigma


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sigma-pg", type=float, default=None)
    p.add_argument("--from-json", type=pathlib.Path, default=None)
    p.add_argument("--current-rounds", type=int, default=None)
    args = p.parse_args()
    sigma = args.sigma_pg
    if args.from_json:
        sigma = load_sigma_from_json(args.from_json)
    if sigma is None:
        raise SystemExit("pass --sigma-pg or --from-json")
    if float(sigma) <= 0:
        raise SystemExit("sigma_pg must be > 0")
    out = recommend_rounds(float(sigma), args.current_rounds)
    print(json.dumps(out, indent=2))
    if out.get("stop_and_report_to_pl"):
        print(
            f"\nSTOP: {out.get('stop_reason')} "
            f"(corrected_p90_rounds={out['corrected_p90_rounds']}, "
            f"σ={out['sigma_pg']}). Report to Project Lead (A3.2); "
            "do not invade σ_pg openings 34201–34700.",
            file=sys.stderr,
        )
        raise SystemExit(3)
    if out["must_raise"]:
        print(
            f"\nACTION: raise H5 -rounds from {out['current_rounds']} to "
            f"{out['recommended_rounds']} (never lower; A3.2).",
            file=sys.stderr,
        )
        raise SystemExit(2)


if __name__ == "__main__":
    main()
