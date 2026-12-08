#!/usr/bin/env python3
"""Unit tests: GSPRT goldens + structural gate."""

from __future__ import annotations

import json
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
        ALPHA_I,
        CLOCK_ONLY_L2_NODE_CAP_AT_10_PLUS_0_1,
        CONFIRMATORY_FAMILY_SIZE,
        H5_MAX_ROUNDS,
        H5_SPRT,
        SIGMA_START,
        confirmatory_alpha,
        h5_build_ready,
    )

    assert approx(ALPHA_I, 0.00625)
    assert CONFIRMATORY_FAMILY_SIZE == 8
    assert H5_SPRT["rounds"] == 20_000
    assert H5_SPRT["nodes"] == 1_000_000_000
    assert H5_SPRT["tc"] is None
    assert H5_SPRT["alpha"] == ALPHA_I
    assert H5_SPRT["opening_order"] == "sequential"
    assert H5_SPRT["truncation"]["at_cap"] == "INCONCLUSIVE"
    assert H5_SPRT["truncation"]["ci_98_75"] == "information_only"
    assert "T-a" in H5_SPRT["build_selection"]["blocking_trips"]
    assert "T-edge" in H5_SPRT["build_selection"]["non_blocking_trips"]
    assert H5_SPRT["build_selection"]["tie_break"] == "rho=1e-3"
    assert CLOCK_ONLY_L2_NODE_CAP_AT_10_PLUS_0_1 == 27_160
    assert H5_MAX_ROUNDS == 34_200
    assert SIGMA_START == 34_201
    assert approx(confirmatory_alpha(ALPHA_I, 2), 0.003125)
    ok, msg = h5_build_ready(
        {
            "commit": "PLACEHOLDER",
            "param_hash": "PLACEHOLDER",
            "selection_rule": "x",
            "selection_rule_declared_before_first_fit": True,
        }
    )
    assert not ok
    assert "f1_or_tsat" in msg or "PLACEHOLDER" in msg or "blocked" in msg.lower()
    # S-4: default f1 block without PL clearance.
    blocked, bmsg = h5_build_ready(
        {
            "commit": "abc123",
            "param_hash": "deadbeef",
            "tuned_uci_path": "/tmp/tuned.uci",
            "selection_rule": "lowest Texel MSE",
            "selection_rule_declared_before_first_fit": True,
            # f1_or_tsat_trip_blocks_h5 omitted → defaults true
        }
    )
    assert not blocked
    assert "pl_clearance" in bmsg or "blocked" in bmsg.lower()
    ok2, _ = h5_build_ready(
        {
            "commit": "abc123",
            "param_hash": "deadbeef",
            "tuned_uci_path": "/tmp/tuned.uci",
            "selection_rule": "lowest Texel MSE",
            "selection_rule_declared_before_first_fit": True,
            "f1_or_tsat_trip_blocks_h5": True,
            "pl_clearance_amendment": "PL-A1-clearance-2026-12-08",
        }
    )
    assert ok2
    ok3, _ = h5_build_ready(
        {
            "commit": "abc123",
            "param_hash": "deadbeef",
            "tuned_uci_path": "/tmp/tuned.uci",
            "selection_rule": "lowest Texel MSE",
            "selection_rule_declared_before_first_fit": True,
            "f1_or_tsat_trip_blocks_h5": False,
        }
    )
    assert ok3


def test_confirmatory_alpha_equals_00625_over_k() -> None:
    """A1.6: every sequential/TOST confirmatory test uses α_i = 0.00625/k."""
    from harness.registration import (
        ALPHA_I,
        CONFIRMATORY_FAMILY_SIZE,
        CONFIRMATORY_SEQUENTIAL_TOST,
        FAMILYWISE_ALPHA,
        H2_SPRT,
        confirmatory_alpha,
    )

    assert CONFIRMATORY_FAMILY_SIZE == 8
    assert approx(FAMILYWISE_ALPHA / CONFIRMATORY_FAMILY_SIZE, ALPHA_I)
    assert approx(ALPHA_I, 0.00625)
    assert set(CONFIRMATORY_SEQUENTIAL_TOST) == {"H2", "H3", "H5", "H7"}
    assert H2_SPRT.get("intersection") is True
    assert H2_SPRT.get("levels") == (0, 1)
    for k in (1, 2, 3):
        expected = 0.00625 / k
        for name, spec in CONFIRMATORY_SEQUENTIAL_TOST.items():
            assert approx(spec["alpha"], ALPHA_I), name
            assert approx(confirmatory_alpha(spec["alpha"], k), expected), f"{name} k={k}"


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
        assert_h5_rounds(34201)
        raise AssertionError("expected H5 cap refuse")
    except RuntimeError:
        pass


def test_refuses_start_rounds_past_slice_end() -> None:
    """Harness must refuse start+rounds-1 > slice_end (no wrap)."""
    from harness.book import assert_no_wrap

    assert_no_wrap(start_1based=1, rounds=34200, slice_end=34200)
    assert_no_wrap(start_1based=34201, rounds=500, slice_end=34700)
    try:
        assert_no_wrap(start_1based=34201, rounds=501, slice_end=34700)
        raise AssertionError("expected refuse for start+rounds-1 > slice_end")
    except RuntimeError as exc:
        assert "no-wrap" in str(exc)
    try:
        assert_no_wrap(start_1based=20001, rounds=28001, slice_end=48000)
        raise AssertionError("expected refuse")
    except RuntimeError as exc:
        assert "no-wrap" in str(exc)


def _assert_post_run_aborts(post: dict) -> None:
    """Mirror run_match abort contract: invalid ⇒ RuntimeError (non-zero exit)."""
    if not post["ok"]:
        raise RuntimeError(
            f"A1-rev1 post-run validator FAILED ({post['invalid_reason']}): "
            f"time_forfeits={post['time_forfeit_count']} "
            f"l2_to_l1_demotions={post['l2_to_l1_demotion_count']}"
        )


def test_post_run_validator_rejects_time_forfeit() -> None:
    """Synthetic time forfeit ⇒ post_run_validate ok=False; harness exits non-zero."""
    import tempfile

    from harness.match import post_run_validate

    td = pathlib.Path(tempfile.mkdtemp())
    pgn = td / "forfeit.pgn"
    pgn.write_text(
        '[Event "t"]\n[White "A"]\n[Black "B"]\n[Result "0-1"]\n\n'
        "1. e4 e5 2. Nf3 {White forfeits on time} 0-1\n\n"
        '[Event "t"]\n[White "B"]\n[Black "A"]\n[Result "1-0"]\n\n'
        "1. e4 e5 1-0\n",
        encoding="utf-8",
    )
    post = post_run_validate(
        pgn_path=pgn,
        engine_log="",
        move_rows=[],
        expected_level=1,
        opening_start_1based=1,
    )
    assert post["ok"] is False
    assert post["time_forfeit_count"] >= 1
    assert post["invalid_reason"] == "time_forfeit"
    assert 1 in post["time_forfeit_opening_indices"]
    try:
        _assert_post_run_aborts(post)
        raise AssertionError("expected RuntimeError")
    except RuntimeError as exc:
        assert "time_forfeit" in str(exc)


def test_post_run_validator_rejects_l2_to_l1_demotion() -> None:
    """Synthetic L2→L1 demotion in move log ⇒ post_run_validate ok=False."""
    from harness.match import post_run_validate

    rows = [
        {
            "engine": "A",
            "position": "startpos",
            "level": 1,  # demotion while expected Level 2
            "param_hash": "abc",
            "evaluations": 1,
            "nodes": 1,
            "seldepth": 1,
            "budget_exhausted": False,
        }
    ]
    post = post_run_validate(
        pgn_path=pathlib.Path("/nonexistent.pgn"),
        engine_log="",
        move_rows=rows,
        expected_level=2,
        opening_start_1based=1,
    )
    assert post["ok"] is False
    assert post["l2_to_l1_demotion_count"] == 1
    assert post["invalid_reason"] == "l2_to_l1_demotion"
    try:
        _assert_post_run_aborts(post)
        raise AssertionError("expected RuntimeError")
    except RuntimeError as exc:
        assert "l2_to_l1_demotion" in str(exc)


def test_integration_fastchess_termination_forfeit_and_l2_demotion() -> None:
    """S-5: real post_run_validate path on fastchess-format Termination + L2→L1."""
    import tempfile

    from harness.match import post_run_validate

    td = pathlib.Path(tempfile.mkdtemp())
    pgn = td / "fastchess_forfeit.pgn"
    # fastchess-style headers including [Termination "time forfeit"].
    pgn.write_text(
        '[Event "sigma"]\n[Site "?"]\n[Date "2026.12.08"]\n'
        '[Round "1"]\n[White "Nabla-L2-A"]\n[Black "Nabla-L2-B"]\n'
        '[Result "0-1"]\n[Termination "time forfeit"]\n'
        '[TimeControl "-"]\n\n'
        "1. e4 e5 2. Nf3 Nc6 0-1\n\n"
        '[Event "sigma"]\n[Site "?"]\n[Date "2026.12.08"]\n'
        '[Round "1"]\n[White "Nabla-L2-B"]\n[Black "Nabla-L2-A"]\n'
        '[Result "1-0"]\n[Termination "normal"]\n\n'
        "1. e4 e5 1-0\n",
        encoding="utf-8",
    )
    post_f = post_run_validate(
        pgn_path=pgn,
        engine_log="",
        move_rows=[],
        expected_level=2,
        opening_start_1based=34201,
    )
    assert post_f["ok"] is False
    assert post_f["time_forfeit_count"] >= 1
    assert post_f["invalid_reason"] in (
        "time_forfeit",
        "time_forfeit_and_l2_to_l1_demotion",
    )
    try:
        _assert_post_run_aborts(post_f)
        raise AssertionError("expected RuntimeError on Termination time forfeit")
    except RuntimeError as exc:
        assert "time_forfeit" in str(exc)

    demotion_rows = [
        {
            "engine": "Nabla-L2-A",
            "position": "startpos moves e2e4",
            "level": 1,
            "param_hash": "abc",
            "evaluations": 10,
            "nodes": 100,
            "seldepth": 2,
            "budget_exhausted": False,
        }
    ]
    post_d = post_run_validate(
        pgn_path=pathlib.Path("/nonexistent.pgn"),
        engine_log="info string low time fallback",
        move_rows=demotion_rows,
        expected_level=2,
        opening_start_1based=1,
    )
    assert post_d["ok"] is False
    assert post_d["l2_to_l1_demotion_count"] == 1
    try:
        _assert_post_run_aborts(post_d)
        raise AssertionError("expected RuntimeError on L2→L1 demotion")
    except RuntimeError as exc:
        assert "l2_to_l1_demotion" in str(exc)


def test_sigma_requires_tuned_no_perturb() -> None:
    """S-1 / PL(a): measure-sigma-pg requires --tuned; no --perturb-milli."""
    import run_harness as rh

    p = rh.build_parser()
    try:
        p.parse_args(["measure-sigma-pg"])
        raise AssertionError("expected SystemExit: --tuned required")
    except SystemExit as exc:
        assert exc.code != 0
    ns = p.parse_args(["measure-sigma-pg", "--tuned", "/no/such/tuned.uci"])
    assert ns.tuned.name.endswith("tuned.uci")
    assert not hasattr(ns, "perturb_milli")
    sigma_parser = p._subparsers._group_actions[0].choices["measure-sigma-pg"]
    flat = [o for a in sigma_parser._actions for o in a.option_strings]
    assert "--perturb-milli" not in flat
    assert "--tuned" in flat
    h5_parser = p._subparsers._group_actions[0].choices["run-h5"]
    h5_flat = [o for a in h5_parser._actions for o in a.option_strings]
    assert "--tuned" in h5_flat
    assert "run-exploratory-nelo" in p._subparsers._group_actions[0].choices

    from harness.tuned import load_tuned_param_options

    try:
        load_tuned_param_options(pathlib.Path("/no/such/tuned.uci"))
        raise AssertionError("expected missing tuned refuse")
    except RuntimeError as exc:
        assert "not found" in str(exc)


def test_stand_in_sigma_marked_not_for_n() -> None:
    """Committed sigma_pg_L0 / A′ outputs are tooling stand-ins."""
    root = ROOT / "benchmarks" / "harness"
    for name in (
        "sigma_pg_L0.json",
        "ava_prime_L1.json",
        "validate_ava_prime_L1.json",
    ):
        data = json.loads((root / name).read_text(encoding="utf-8"))
        assert data.get("stand_in") is True, name
        assert data.get("not_for_N") is True, name


def test_shuffle_lock_sha256_constants() -> None:
    """Locked seeds + expected shuffled SHA256s are present and consistent."""
    from harness.book import load_shuffle_lock
    from harness.registration import (
        BOOK_8MOVES_SHA256,
        BOOK_8MOVES_SHUF_SHA256,
        BOOK_NOOB_SHA256,
        BOOK_NOOB_SHUF_SHA256,
    )

    lock = load_shuffle_lock()
    m8 = lock["books"]["8moves_v3"]
    mn = lock["books"]["noob_3moves"]
    assert m8["shuffle_seed"] == 20261208
    assert mn["shuffle_seed"] == 20261208
    assert m8["source_sha256"] == BOOK_8MOVES_SHA256
    assert mn["source_sha256"] == BOOK_NOOB_SHA256
    assert m8["shuffled_sha256"] == BOOK_8MOVES_SHUF_SHA256
    assert mn["shuffled_sha256"] == BOOK_NOOB_SHUF_SHA256
    assert len(m8["shuffled_sha256"]) == 64
    assert len(mn["shuffled_sha256"]) == 64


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
