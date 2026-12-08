#!/usr/bin/env python3
"""Unit tests for pentanomial / normalized GSPRT against fishtest reference values.

Reference implementation: official-stockfish/fishtest
  server/fishtest/stats/LLRcalc.py (LLR_normalized, LLR_logistic).

Golden numbers were produced by executing that module's formulas in-process
(identical brentq MLE path; see tools/benchmark/harness/gsprt.py).
"""

from __future__ import annotations

import math
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "benchmark"))

from harness.envelope import (  # noqa: E402
    EnvelopeTolerances,
    MoveRecord,
    build_envelope,
    check_envelope,
)
from harness.gsprt import (  # noqa: E402
    GSPRT,
    GSPRTConfig,
    GSPRTDecision,
    NELO_DIVIDED_BY_NT,
    llr_logistic,
    llr_normalized,
    pentanomial_elo_ci,
    score_to_elo,
)


def approx(a: float, b: float, tol: float = 1e-6) -> bool:
    return abs(a - b) <= tol * max(1.0, abs(b))


def test_nelo_constant() -> None:
    assert approx(NELO_DIVIDED_BY_NT, 347.43558552260146, 1e-12)


def test_llr_normalized_symmetric_drawish() -> None:
    ptnml = [20, 40, 80, 40, 20]
    llr = llr_normalized(0.0, 5.0, ptnml)
    assert approx(llr, -0.041418934059906945, 1e-9), llr


def test_llr_normalized_h1_pattern() -> None:
    ptnml = [2, 5, 20, 40, 80]
    llr = llr_normalized(0.0, 5.0, ptnml)
    assert approx(llr, 2.333468273620842, 1e-9), llr


def test_llr_normalized_h0_pattern() -> None:
    ptnml = [80, 40, 20, 5, 2]
    llr = llr_normalized(0.0, 5.0, ptnml)
    assert approx(llr, -2.3907781638079535, 1e-9), llr


def test_llr_normalized_h1_scaled_crosses_bound() -> None:
    ptnml = [4, 10, 40, 80, 160]  # 2× the h1 pattern
    llr = llr_normalized(0.0, 5.0, ptnml)
    assert approx(llr, 4.666936547241684, 1e-9), llr
    assert llr > math.log(0.95 / 0.05)


def test_llr_logistic_golden() -> None:
    ptnml = [10, 20, 40, 20, 10]
    llr = llr_logistic(0.0, 5.0, ptnml)
    assert approx(llr, -0.03450685095168987, 1e-9), llr


def test_trinomial_normalized() -> None:
    results = [100, 200, 100]  # L,D,W
    llr = llr_normalized(0.0, 5.0, results)
    assert approx(llr, -0.04141893450393397, 1e-9), llr


def test_gsprt_accept_h0() -> None:
    cfg = GSPRTConfig(elo0=0, elo1=5, alpha=0.05, beta=0.05, max_games=10_000)
    g = GSPRT(config=cfg)
    # 2× the clear-H0 pentanomial pattern.
    g.ptnml = [160, 80, 40, 10, 4]
    g.wins, g.losses, g.draws = 0, 0, 0  # WLD unused for LLR
    # Invent WLD consistent-ish with pairs for summary only.
    g.losses, g.draws, g.wins = 400, 100, 88
    assert g.recompute() == GSPRTDecision.ACCEPT_H0
    assert g.llr <= cfg.lower_bound


def test_gsprt_accept_h1_on_crush() -> None:
    cfg = GSPRTConfig(elo0=0, elo1=5, alpha=0.05, beta=0.05, max_games=4000)
    g = GSPRT(config=cfg)
    for _ in range(200):
        g.add_pair(1.0, 1.0)
        if g.decision != GSPRTDecision.CONTINUE:
            break
    assert g.decision == GSPRTDecision.ACCEPT_H1, g.summary()


def test_gsprt_bounds() -> None:
    cfg = GSPRTConfig(alpha=0.05, beta=0.05)
    assert approx(cfg.lower_bound, math.log(0.05 / 0.95))
    assert approx(cfg.upper_bound, math.log(0.95 / 0.05))


def test_pentanomial_elo_ci_centered() -> None:
    elo, lo, hi = pentanomial_elo_ci([10, 20, 40, 20, 10])
    assert elo is not None and lo is not None and hi is not None
    assert abs(elo) < 1.0
    assert lo < elo < hi


def test_score_to_elo() -> None:
    assert abs(score_to_elo(0.5)) < 1e-9
    assert score_to_elo(0.75) > 100


def test_regularize_zero_bins_finite() -> None:
    llr = llr_normalized(0.0, 5.0, [0, 0, 50, 30, 20])
    assert math.isfinite(llr)


def test_envelope_gate_strict_ply_and_hash() -> None:
    recs = [
        MoveRecord(level=1, param_hash="abc", nodes=100, evaluations=90, seldepth=2),
        MoveRecord(level=1, param_hash="abc", nodes=120, evaluations=100, seldepth=2),
        MoveRecord(level=1, param_hash="abc", nodes=110, evaluations=95, seldepth=1),
    ]
    base = build_envelope(recs)
    # Self-check passes.
    assert check_envelope(base, base).passed
    # Wrong hash fails.
    bad_hash = build_envelope(
        [MoveRecord(level=1, param_hash="zzz", nodes=100, evaluations=90, seldepth=2)]
        * 3
    )
    r = check_envelope(bad_hash, base)
    assert not r.passed and any("param_hash" in f for f in r.failures)
    # Max ply +1 fails with zero tolerance.
    high_ply = build_envelope(
        [MoveRecord(level=1, param_hash="abc", nodes=100, evaluations=90, seldepth=3)]
        * 3
    )
    r = check_envelope(high_ply, base, EnvelopeTolerances())
    assert not r.passed and any("max_ply" in f for f in r.failures)
    # Node bump within 1.5% passes; beyond fails.
    mild = build_envelope(
        [
            MoveRecord(
                level=1,
                param_hash="abc",
                nodes=int(base.mean_nodes * 1.01),
                evaluations=90,
                seldepth=2,
            )
        ]
        * 20
    )
    assert check_envelope(mild, base).passed
    hot = build_envelope(
        [
            MoveRecord(
                level=1,
                param_hash="abc",
                nodes=int(base.mean_nodes * 1.05),
                evaluations=90,
                seldepth=2,
            )
        ]
        * 20
    )
    assert not check_envelope(hot, base).passed


def main() -> None:
    tests = [v for k, v in globals().items() if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in tests:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL {fn.__name__}: {exc}")
    if failed:
        raise SystemExit(f"{failed}/{len(tests)} failed")
    print(f"all {len(tests)} passed")


if __name__ == "__main__":
    main()
