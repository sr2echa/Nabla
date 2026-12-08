#!/usr/bin/env python3
"""Unit tests: GSPRT goldens + structural gate."""

from __future__ import annotations

import math
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "benchmark"))

from harness.gsprt import (  # noqa: E402
    GSPRT,
    GSPRTConfig,
    GSPRTDecision,
    NELO_DIVIDED_BY_NT,
    llr_logistic,
    llr_normalized,
)
from harness.structural import (  # noqa: E402
    SELDEPTH_LIMIT,
    MoveRecord,
    check_structural,
    option_diff_allowed,
)


def approx(a: float, b: float, tol: float = 1e-6) -> bool:
    return abs(a - b) <= tol * max(1.0, abs(b))


def test_nelo_constant() -> None:
    assert approx(NELO_DIVIDED_BY_NT, 347.43558552260146, 1e-12)


def test_llr_normalized_goldens() -> None:
    assert approx(llr_normalized(0.0, 5.0, [20, 40, 80, 40, 20]), -0.041418934059906945, 1e-9)
    assert approx(llr_normalized(0.0, 5.0, [2, 5, 20, 40, 80]), 2.333468273620842, 1e-9)
    assert approx(llr_normalized(0.0, 5.0, [80, 40, 20, 5, 2]), -2.3907781638079535, 1e-9)


def test_llr_logistic_golden() -> None:
    assert approx(llr_logistic(0.0, 5.0, [10, 20, 40, 20, 10]), -0.03450685095168987, 1e-9)
    # Protocol bounds [0,10]
    llr = llr_logistic(0.0, 10.0, [10, 20, 40, 20, 10])
    assert math.isfinite(llr)


def test_gsprt_accept_h1() -> None:
    g = GSPRT(config=GSPRTConfig(elo0=0, elo1=5, alpha=0.05, beta=0.05, max_games=10_000))
    for _ in range(200):
        g.add_pair(1.0, 1.0)
        if g.decision != GSPRTDecision.CONTINUE:
            break
    assert g.decision == GSPRTDecision.ACCEPT_H1


def test_gsprt_bounds_confirmatory() -> None:
    cfg = GSPRTConfig(alpha=0.00625, beta=0.05)
    assert approx(cfg.lower_bound, math.log(0.05 / (1 - 0.00625)))
    assert approx(cfg.upper_bound, math.log((1 - 0.05) / 0.00625))


def test_seldepth_limits_from_code() -> None:
    assert SELDEPTH_LIMIT[0] == 2
    assert SELDEPTH_LIMIT[1] == 32
    assert SELDEPTH_LIMIT[2] == 32


def test_registration_alpha_and_h5_refuse() -> None:
    from harness.registration import (
        CLOCK_ONLY_L2_NODE_CAP_AT_10_PLUS_0_1,
        H5_MAX_ROUNDS,
        H5_PROTOCOL_ALPHA,
        H5_SPRT,
        SEQUENTIAL_FAMILY_SIZE,
        SIGMA_START,
        confirmatory_alpha,
        h5_build_ready,
    )

    assert approx(H5_PROTOCOL_ALPHA, 0.00625)
    assert SEQUENTIAL_FAMILY_SIZE == 4
    assert H5_SPRT["rounds"] == 20_000
    assert H5_SPRT["nodes"] == 1_000_000_000
    assert H5_SPRT["tc"] is None
    assert H5_SPRT["opening_order"] == "sequential"
    assert H5_SPRT["truncation"]["at_cap"] == "INCONCLUSIVE"
    assert H5_SPRT["truncation"]["ci_98_75"] == "information_only"
    assert "T-a" in H5_SPRT["build_selection"]["blocking_trips"]
    assert "T-edge" in H5_SPRT["build_selection"]["non_blocking_trips"]
    assert H5_SPRT["build_selection"]["tie_break"] == "rho=1e-3"
    assert CLOCK_ONLY_L2_NODE_CAP_AT_10_PLUS_0_1 == 27_160
    assert H5_MAX_ROUNDS == 34_200
    assert SIGMA_START == 34_201
    assert approx(confirmatory_alpha(0.00625, 2), 0.003125)
    ok, _ = h5_build_ready(
        {
            "commit": "PLACEHOLDER",
            "param_hash": "PLACEHOLDER",
            "selection_rule": "x",
            "selection_rule_declared_before_first_fit": True,
        }
    )
    assert not ok
    ok2, _ = h5_build_ready(
        {
            "commit": "abc123",
            "param_hash": "deadbeef",
            "selection_rule": "lowest Texel MSE",
            "selection_rule_declared_before_first_fit": True,
        }
    )
    assert ok2


def test_confirmatory_refuses_random_order() -> None:
    from harness.book import assert_confirmatory_order, assert_h5_rounds, assert_no_wrap

    assert_confirmatory_order("sequential")
    try:
        assert_confirmatory_order("random")
        raise AssertionError("expected refuse")
    except RuntimeError as exc:
        assert "N-D" in str(exc)
    assert_no_wrap(start_1based=34201, rounds=500, slice_end=34700)
    try:
        assert_no_wrap(start_1based=34201, rounds=501, slice_end=34700)
        raise AssertionError("expected wrap refuse")
    except RuntimeError:
        pass
    try:
        assert_h5_rounds(34201)
        raise AssertionError("expected H5 cap refuse")
    except RuntimeError:
        pass


def test_ava_prime_pass_criteria() -> None:
    from harness.registration import AVA_PRIME_DIAGNOSTIC

    g = {"ptnml": [1, 0, 10, 0, 2], "llr": 0.1}
    occupied = sum(1 for c in g["ptnml"] if c > 0)
    assert occupied >= AVA_PRIME_DIAGNOSTIC["pass_criteria"]["min_occupied_ptnml_bins"]
    assert math.isfinite(g["llr"])
    # Middle-only fails the diagnostic (≥2 bins required).
    assert sum(1 for c in [0, 0, 80, 0, 0] if c > 0) < 2


def test_sigma_pg_formula() -> None:
    from harness.sigma_pg import sigma_pg_from_ptnml

    # Symmetric middle-only → σ_pg = 0
    s = sigma_pg_from_ptnml([0, 0, 100, 0, 0])
    assert approx(s["sigma_pg"], 0.0)
    # Uniform over five bins
    s2 = sigma_pg_from_ptnml([20, 20, 20, 20, 20])
    assert s2["sigma_pg"] > 0.4


def test_structural_gate() -> None:
    recs = [
        MoveRecord(level=1, param_hash="abc", nodes=10, evaluations=9, seldepth=4),
        MoveRecord(level=1, param_hash="abc", nodes=12, evaluations=10, seldepth=5),
    ]
    ok = check_structural(
        recs,
        expected_level=1,
        expected_param_hash="abc",
        baseline_binary_sha256="b" * 64,
        candidate_binary_sha256="b" * 64,
        baseline_options={"Level": 1, "Temperature": 0},
        candidate_options={"Level": 1, "Temperature": 0},
    )
    assert ok.passed

    bad_bin = check_structural(
        recs,
        expected_level=1,
        expected_param_hash="abc",
        baseline_binary_sha256="b" * 64,
        candidate_binary_sha256="c" * 64,
        baseline_options={"Level": 1},
        candidate_options={"Level": 1},
    )
    assert not bad_bin.passed

    bad_opt = option_diff_allowed({"Level": 1}, {"Level": 2})
    assert bad_opt

    # Param_* may differ.
    assert not option_diff_allowed(
        {"Level": 1, "Param_chi": 350},
        {"Level": 1, "Param_chi": 400},
    )

    exhausted = check_structural(
        [MoveRecord(level=1, param_hash="abc", nodes=1, evaluations=1, seldepth=1, budget_exhausted=True)],
        expected_level=1,
        expected_param_hash="abc",
        baseline_binary_sha256="b" * 64,
        candidate_binary_sha256="b" * 64,
        baseline_options={"Level": 1},
        candidate_options={"Level": 1},
    )
    assert not exhausted.passed

    over_ply = check_structural(
        [MoveRecord(level=0, param_hash="abc", nodes=1, evaluations=1, seldepth=3)],
        expected_level=0,
        expected_param_hash="abc",
        baseline_binary_sha256="b" * 64,
        candidate_binary_sha256="b" * 64,
        baseline_options={"Level": 0},
        candidate_options={"Level": 0},
    )
    assert not over_ply.passed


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
