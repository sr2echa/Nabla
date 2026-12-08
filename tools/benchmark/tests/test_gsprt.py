#!/usr/bin/env python3
"""Unit tests: GSPRT goldens + structural gate."""

from __future__ import annotations

import json
import math
import os
import pathlib
import sys

import pytest

# Allow run_match inject=… in this test module only.
os.environ["NABLA_HARNESS_TEST_INJECT"] = "1"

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


def _mock_fastchess_stdout() -> str:
    return (
        "Games: 2, Wins: 1, Losses: 1, Draws: 0\n"
        "Ptnml(0-2): [0, 1, 0, 1, 0]\n"
    )


def _tel_line(engine: str, level: int, param_hash: str) -> str:
    # Matches ENGINE_TELEMETRY_RE in match.py (fastchess engine log format).
    return (
        f"0 {engine} ---> info string nabla_telemetry level={level} "
        f"param_hash={param_hash} evaluations=10 nodes=100 seldepth=2 "
        f"budget_exhausted=0"
    )


def test_integration_run_match_forfeit_and_l2_demotion() -> None:
    """S-5: drive run_match (inject mock fastchess) for forfeit + L2→L1 demotion."""
    import tempfile

    from harness.config import EngineConfig
    from harness.match import run_match

    td = pathlib.Path(tempfile.mkdtemp())
    book = td / "book.pgn"
    book.write_text(
        '[Event "o1"]\n[Result "*"]\n\n1. e4 e5 *\n\n'
        '[Event "o2"]\n[Result "*"]\n\n1. d4 d5 *\n',
        encoding="utf-8",
    )

    forfeit_pgn = (
        '[Event "sigma"]\n[White "Nabla-L2-A"]\n[Black "Nabla-L2-B"]\n'
        '[Result "0-1"]\n[Termination "time forfeit"]\n\n'
        "1. e4 e5 0-1\n\n"
        '[Event "sigma"]\n[White "Nabla-L2-B"]\n[Black "Nabla-L2-A"]\n'
        '[Result "1-0"]\n[Termination "normal"]\n\n'
        "1. e4 e5 1-0\n"
    )
    eng_a = EngineConfig(name="Nabla-L2-A", kind="nabla", options={"Level": 2})
    eng_b = EngineConfig(name="Nabla-L2-B", kind="nabla", options={"Level": 2})
    try:
        run_match(
            tag="s5_forfeit_inject",
            eng_a=eng_a,
            eng_b=eng_b,
            level=2,
            book=book,
            seed=1,
            rounds=1,
            elo0=-1000,
            elo1=1000,
            alpha=0.05,
            beta=0.05,
            elo_model="normalized",
            label="s5_forfeit",
            opening_order="sequential",
            confirmatory=False,
            expected_param_hash="deadbeef",
            do_replay=False,
            abort_on_structural_fail=False,
            inject={
                "stdout": _mock_fastchess_stdout(),
                "pgn": forfeit_pgn,
                "log": "",
            },
        )
        raise AssertionError("expected RuntimeError on Termination time forfeit")
    except RuntimeError as exc:
        assert "time_forfeit" in str(exc)

    # Demotion half: real-path telemetry rows via engine log parse (not hand-built
    # move_rows). Level=1 in telemetry while match expected_level=2.
    demotion_log = "\n".join(
        [
            "0 Nabla-L2-A <--- position startpos moves e2e4",
            "0 Nabla-L2-A <--- go nodes 1000000000",
            _tel_line("Nabla-L2-A", 1, "aaa111"),
            "0 Nabla-L2-A ---> bestmove e7e5",
            "0 Nabla-L2-B <--- position startpos moves e2e4 e7e5",
            "0 Nabla-L2-B <--- go nodes 1000000000",
            _tel_line("Nabla-L2-B", 2, "bbb222"),
            "0 Nabla-L2-B ---> bestmove g1f3",
        ]
    )
    try:
        run_match(
            tag="s5_demotion_inject",
            eng_a=eng_a,
            eng_b=eng_b,
            level=2,
            book=book,
            seed=1,
            rounds=1,
            elo0=-1000,
            elo1=1000,
            alpha=0.05,
            beta=0.05,
            elo_model="normalized",
            label="s5_demotion",
            opening_order="sequential",
            confirmatory=False,
            expected_param_hash="deadbeef",
            do_replay=False,
            abort_on_structural_fail=False,
            inject={
                "stdout": _mock_fastchess_stdout(),
                "pgn": '[Event "x"]\n[Result "1-0"]\n\n1. e4 e5 1-0\n',
                "log": demotion_log,
            },
        )
        raise AssertionError("expected RuntimeError on L2→L1 demotion")
    except RuntimeError as exc:
        assert "l2_to_l1_demotion" in str(exc)


def test_tuned_param_validation_evaluator_cases() -> None:
    """S-1b: refuse option-line, wrong case, non-Param, non-int, float, OOR."""
    import tempfile

    from harness.tuned import discover_param_catalog, load_tuned_param_options

    cat = discover_param_catalog()
    assert "Param_chi" in cat
    td = pathlib.Path(tempfile.mkdtemp())

    def refuse(name: str, body: str, *, json_file: bool = False) -> None:
        path = td / (name + (".json" if json_file else ".uci"))
        path.write_text(body, encoding="utf-8")
        try:
            load_tuned_param_options(path, catalog=cat)
            raise AssertionError(f"expected refuse for {name}")
        except RuntimeError:
            pass

    refuse("option_line", "option name Param_xi type spin default 800 min 0 max 3000\n")
    refuse("wrong_case", "setoption name param_chi value 351\n")
    refuse("non_param_json", '{"note": "x", "Param_chi": 351}\n', json_file=True)
    refuse("non_integer", "setoption name Param_chi value abc\n")
    refuse("pawn_float_uci", "setoption name Param_chi value 0.35\n")
    refuse("pawn_float_json", '{"Param_chi": 0.35}\n', json_file=True)
    refuse("out_of_range", "setoption name Param_chi value 99999\n")

    ok = td / "ok.uci"
    ok.write_text("setoption name Param_chi value 351\n", encoding="utf-8")
    got = load_tuned_param_options(ok, catalog=cat)
    assert got == {"Param_chi": 351}


def test_tuned_equals_baseline_is_invalid() -> None:
    """S-1b (d): identical telemetry param_hash ⇒ INVALID / raise."""
    import tempfile

    from harness.config import EngineConfig
    from harness.match import run_match

    td = pathlib.Path(tempfile.mkdtemp())
    book = td / "book.pgn"
    book.write_text('[Event "o"]\n[Result "*"]\n\n1. e4 *\n', encoding="utf-8")
    same = "c3deee9880eb64dc"
    log = "\n".join(
        [
            "0 Nabla-L1-baseline <--- position startpos",
            "0 Nabla-L1-baseline <--- go nodes 1000000000",
            _tel_line("Nabla-L1-baseline", 1, same),
            "0 Nabla-L1-baseline ---> bestmove e2e4",
            "0 Nabla-L1-tuned <--- position startpos moves e2e4",
            "0 Nabla-L1-tuned <--- go nodes 1000000000",
            _tel_line("Nabla-L1-tuned", 1, same),
            "0 Nabla-L1-tuned ---> bestmove e7e5",
        ]
    )
    a = EngineConfig(name="Nabla-L1-baseline", kind="nabla", options={"Level": 1})
    b = EngineConfig(
        name="Nabla-L1-tuned",
        kind="nabla",
        options={"Level": 1, "Param_chi": 351},
    )
    try:
        run_match(
            tag="s1b_same_hash",
            eng_a=a,
            eng_b=b,
            level=1,
            book=book,
            seed=1,
            rounds=1,
            elo0=-1000,
            elo1=1000,
            alpha=0.05,
            beta=0.05,
            elo_model="normalized",
            label="sigma_pg",
            opening_order="sequential",
            confirmatory=False,
            expected_param_hash=same,
            do_replay=False,
            require_param_hash_divergence=True,
            inject={
                "stdout": _mock_fastchess_stdout(),
                "pgn": '[Event "x"]\n[Result "1/2-1/2"]\n\n1. e4 e5 1/2-1/2\n',
                "log": log,
            },
        )
        raise AssertionError("expected structural FAIL for tuned==baseline hash")
    except RuntimeError as exc:
        assert "param_hash" in str(exc).lower() or "structural" in str(exc).lower()


def test_info_string_error_is_structural_fail() -> None:
    import tempfile

    from harness.config import EngineConfig
    from harness.match import run_match

    td = pathlib.Path(tempfile.mkdtemp())
    book = td / "book.pgn"
    book.write_text('[Event "o"]\n[Result "*"]\n\n1. e4 *\n', encoding="utf-8")
    log = (
        "0 Nabla-L1-tuned ---> info string error: invalid option 'Param_nope' "
        "or value '1'\n"
        + _tel_line("Nabla-L1-baseline", 1, "aaa")
        + "\n"
        + _tel_line("Nabla-L1-tuned", 1, "bbb")
        + "\n"
    )
    a = EngineConfig(name="Nabla-L1-baseline", kind="nabla", options={"Level": 1})
    b = EngineConfig(
        name="Nabla-L1-tuned", kind="nabla", options={"Level": 1, "Param_chi": 351}
    )
    try:
        run_match(
            tag="s1b_info_error",
            eng_a=a,
            eng_b=b,
            level=1,
            book=book,
            seed=1,
            rounds=1,
            elo0=-1000,
            elo1=1000,
            alpha=0.05,
            beta=0.05,
            elo_model="normalized",
            label="sigma_pg",
            opening_order="sequential",
            confirmatory=False,
            expected_param_hash="aaa",
            do_replay=False,
            require_param_hash_divergence=True,
            inject={
                "stdout": _mock_fastchess_stdout(),
                "pgn": '[Event "x"]\n[Result "1-0"]\n\n1. e4 1-0\n',
                "log": log,
            },
        )
        raise AssertionError("expected structural FAIL on info string error")
    except RuntimeError as exc:
        assert "info string error" in str(exc).lower() or "structural" in str(exc).lower()


def test_expected_param_hash_deadbeef_not_usable() -> None:
    """N1: declared expected_param_hash=deadbeef that telemetry does not match → INVALID."""
    import tempfile

    from harness.config import EngineConfig
    from harness.match import run_match

    td = pathlib.Path(tempfile.mkdtemp())
    book = td / "book.pgn"
    book.write_text('[Event "o"]\n[Result "*"]\n\n1. e4 *\n', encoding="utf-8")
    log = "\n".join(
        [
            "0 Nabla-A <--- position startpos",
            "0 Nabla-A <--- go nodes 1000000000",
            _tel_line("Nabla-A", 1, "aaaaaaaaaaaaaaaa"),
            "0 Nabla-A ---> bestmove e2e4",
            "0 Nabla-B <--- position startpos moves e2e4",
            "0 Nabla-B <--- go nodes 1000000000",
            _tel_line("Nabla-B", 1, "bbbbbbbbbbbbbbbb"),
            "0 Nabla-B ---> bestmove e7e5",
        ]
    )
    a = EngineConfig(name="Nabla-A", kind="nabla", options={"Level": 1})
    b = EngineConfig(
        name="Nabla-B", kind="nabla", options={"Level": 1, "Param_chi": 351}
    )
    try:
        r = run_match(
            tag="n1_deadbeef",
            eng_a=a,
            eng_b=b,
            level=1,
            book=book,
            seed=1,
            rounds=1,
            elo0=-1000,
            elo1=1000,
            alpha=0.05,
            beta=0.05,
            elo_model="normalized",
            label="sigma_pg",
            opening_order="sequential",
            confirmatory=False,
            expected_param_hash="deadbeef",
            expected_hashes_by_engine={"Nabla-A": "deadbeef", "Nabla-B": "deadbeef"},
            do_replay=False,
            require_param_hash_divergence=True,
            inject={
                "stdout": _mock_fastchess_stdout(),
                "pgn": '[Event "x"]\n[Result "1-0"]\n\n1. e4 1-0\n',
                "log": log,
            },
        )
        assert r.get("usable") is False
        raise AssertionError("expected RuntimeError for deadbeef hash mismatch")
    except RuntimeError as exc:
        assert "expected_param_hash" in str(exc) or "structural" in str(exc).lower()


def test_inject_requires_env_gate() -> None:
    import tempfile

    from harness.config import EngineConfig
    from harness import match as match_mod

    td = pathlib.Path(tempfile.mkdtemp())
    book = td / "book.pgn"
    book.write_text('[Event "o"]\n[Result "*"]\n\n1. e4 *\n', encoding="utf-8")
    a = EngineConfig(name="A", kind="nabla", options={"Level": 1})
    b = EngineConfig(name="B", kind="nabla", options={"Level": 1})
    old = os.environ.pop("NABLA_HARNESS_TEST_INJECT", None)
    try:
        try:
            match_mod.run_match(
                tag="inject_gate",
                eng_a=a,
                eng_b=b,
                level=1,
                book=book,
                seed=1,
                rounds=1,
                elo0=-1000,
                elo1=1000,
                alpha=0.05,
                beta=0.05,
                elo_model="normalized",
                label="t",
                opening_order="sequential",
                confirmatory=False,
                expected_param_hash="x",
                do_replay=False,
                require_param_hash_divergence=False,
                inject={"stdout": _mock_fastchess_stdout(), "pgn": "", "log": ""},
            )
            raise AssertionError("inject without env must refuse")
        except RuntimeError as exc:
            assert "NABLA_HARNESS_TEST_INJECT" in str(exc)
    finally:
        if old is not None:
            os.environ["NABLA_HARNESS_TEST_INJECT"] = old
        else:
            os.environ["NABLA_HARNESS_TEST_INJECT"] = "1"


def test_fastchess_version_gate_fake_binary() -> None:
    """Refuse non-1.8.3 version token (exact parse, not substring)."""
    import tempfile

    from harness.config import parse_fastchess_version_token, require_fastchess_183

    td = pathlib.Path(tempfile.mkdtemp())
    fake = td / "fastchess"
    fake.write_text(
        "#!/bin/sh\necho 'fastchess 9.9.9 bogus'\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    try:
        require_fastchess_183(fake)
        raise AssertionError("expected refuse for non-1.8.3")
    except RuntimeError as exc:
        assert "1.8.3" in str(exc)


def test_fastchess_version_token_rejects_substring_fakes() -> None:
    """Evaluator: substring / suffix fakes must not pass; real line must."""
    from harness.config import parse_fastchess_version_token, require_fastchess_183
    import tempfile

    assert parse_fastchess_version_token("fastchess alpha 1.8.3 compiled for ubuntu") == "1.8.3"
    assert parse_fastchess_version_token("fastchess 1.8.3") == "1.8.3"
    for fake_line in (
        "fastchess alpha 11.8.3 compiled for ubuntu",
        "fastchess 1.8.30",
        "not fastchess 1.8.3",
        "fastchess 11.8.3",
        "fastchess 1.8.3.1",
        "fastchess 1.8.3-rc1",
        "fastchess alpha 1.8.3-rc1 compiled for ubuntu",
    ):
        tok = parse_fastchess_version_token(fake_line)
        assert tok != "1.8.3", fake_line

    td = pathlib.Path(tempfile.mkdtemp())
    for i, line in enumerate(
        (
            "fastchess alpha 11.8.3 compiled for ubuntu",
            "fastchess 1.8.30",
            "not fastchess 1.8.3",
            "fastchess 1.8.3.1",
            "fastchess 1.8.3-rc1",
        )
    ):
        fake = td / f"fc_{i}"
        fake.write_text(
            "#!/bin/sh\nprintf '%s\\n' '" + line.replace("'", "'\\''") + "'\n",
            encoding="utf-8",
        )
        fake.chmod(0o755)
        try:
            require_fastchess_183(fake)
            raise AssertionError(f"expected refuse for {line!r}")
        except RuntimeError as exc:
            assert "1.8.3" in str(exc) or "refused" in str(exc).lower()


def test_fastchess_sha256_mismatch_refused() -> None:
    """Pin SHA256 from hashes.lock.json; refuse mismatch unless override."""
    import tempfile

    from harness.config import require_fastchess_183

    td = pathlib.Path(tempfile.mkdtemp())
    fake = td / "fastchess"
    fake.write_text(
        "#!/bin/sh\necho 'fastchess alpha 1.8.3 compiled for ubuntu-22.04'\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    want = "0" * 64
    try:
        require_fastchess_183(fake, expected_sha256=want)
        raise AssertionError("expected SHA mismatch refuse")
    except RuntimeError as exc:
        assert "SHA256" in str(exc) or "mismatch" in str(exc).lower()
    meta = require_fastchess_183(
        fake, expected_sha256=want, allow_sha_mismatch=True
    )
    assert meta["fastchess_version_token"] == "1.8.3"
    assert meta["fastchess_sha256_ok"] is False
    assert meta["fastchess_sha_mismatch_override"] is True


def test_dirty_tree_tracks_modified_harness_meta() -> None:
    """Tracked edit under benchmarks/harness/ must be dirty (σ/H5 refuse)."""
    import run_harness as rh

    meta = ROOT / "benchmarks" / "harness" / "book_shuffle_meta_8moves.json"
    assert meta.is_file()
    original = meta.read_text(encoding="utf-8")
    try:
        # Force a content change git will see (suffix alone may be a no-op).
        meta.write_text(original + "\n/* harness dirty-tree probe */\n", encoding="utf-8")
        dirty, paths = rh._harness_tree_dirty()
        assert dirty, paths
        assert any("book_shuffle_meta_8moves.json" in p for p in paths), paths
        try:
            rh._require_clean_pinned_tree("deadbeef")
            raise AssertionError("expected dirty-tree refusal")
        except SystemExit as exc:
            assert "dirty" in str(exc).lower()
    finally:
        meta.write_text(original, encoding="utf-8")


def test_require_fastchess_183_gate_default_true() -> None:
    import inspect

    from harness import match as match_mod

    sig = inspect.signature(match_mod.run_match)
    assert sig.parameters["require_fastchess_183_gate"].default is True


def test_params_rs_findall_all_57() -> None:
    from harness.tuned import discover_param_catalog_from_params_rs

    cat = discover_param_catalog_from_params_rs()
    assert len(cat) == 57


def test_duplicate_tuned_keys_refused() -> None:
    import tempfile

    from harness.tuned import discover_param_catalog, load_tuned_param_options

    cat = discover_param_catalog()
    td = pathlib.Path(tempfile.mkdtemp())
    p = td / "dup.uci"
    p.write_text(
        "setoption name Param_chi value 351\n"
        "setoption name Param_chi value 352\n",
        encoding="utf-8",
    )
    try:
        load_tuned_param_options(p, catalog=cat)
        raise AssertionError("expected duplicate refuse")
    except RuntimeError as exc:
        assert "duplicate" in str(exc).lower()


def test_json_duplicate_keys_refused_via_object_pairs_hook() -> None:
    import tempfile

    from harness.tuned import discover_param_catalog, load_tuned_param_options

    cat = discover_param_catalog()
    td = pathlib.Path(tempfile.mkdtemp())
    p = td / "dup.json"
    p.write_text('{"Param_chi":100,"Param_chi":200}\n', encoding="utf-8")
    try:
        load_tuned_param_options(p, catalog=cat)
        raise AssertionError("expected JSON duplicate-key refuse")
    except RuntimeError as exc:
        assert "duplicate" in str(exc).lower()


def test_json_top_level_param_beside_params_wrapper_refused() -> None:
    import tempfile

    from harness.tuned import discover_param_catalog, load_tuned_param_options

    cat = discover_param_catalog()
    td = pathlib.Path(tempfile.mkdtemp())
    p = td / "clash.json"
    p.write_text(
        '{"params": {"Param_chi": 351}, "Param_xi": 800}\n',
        encoding="utf-8",
    )
    try:
        load_tuned_param_options(p, catalog=cat)
        raise AssertionError("expected refuse for Param_* beside params wrapper")
    except RuntimeError as exc:
        assert "params" in str(exc).lower() and "wrapper" in str(exc).lower()


def test_json_non_param_beside_params_wrapper_refused() -> None:
    import tempfile

    from harness.tuned import discover_param_catalog, load_tuned_param_options

    cat = discover_param_catalog()
    td = pathlib.Path(tempfile.mkdtemp())
    p = td / "note.json"
    p.write_text(
        '{"params": {"Param_chi": 351}, "note": "x"}\n',
        encoding="utf-8",
    )
    try:
        load_tuned_param_options(p, catalog=cat)
        raise AssertionError("expected refuse for note beside params wrapper")
    except RuntimeError as exc:
        assert "note" in str(exc).lower() or "wrapper" in str(exc).lower()


def test_sigma_zero_spread_is_invalid() -> None:
    from harness.sigma_pg import sigma_pg_from_ptnml, sigma_spread_ok

    mid = [0, 0, 500, 0, 0]
    stats = sigma_pg_from_ptnml(mid)
    ok, reason = sigma_spread_ok(mid, sigma_pg=stats["sigma_pg"])
    assert not ok
    assert "occupied" in reason or "sigma_pg" in reason
    assert stats["sigma_pg"] == 0.0

    spread = [50, 0, 400, 0, 50]
    stats2 = sigma_pg_from_ptnml(spread)
    ok2, _ = sigma_spread_ok(spread, sigma_pg=stats2["sigma_pg"])
    assert ok2
    assert stats2["sigma_pg"] > 0


def _pytest_skip(reason: str) -> None:
    """Raise pytest.skip when pytest is available; else raise SkipTest-like."""
    try:
        import pytest

        pytest.skip(reason)
    except ImportError:
        raise RuntimeError(f"SKIP: {reason}") from None


def test_book_disjoint_regeneration_leaves_tracked_clean() -> None:
    """σ dry path: regenerating book_disjoint must not dirty tracked files.

    Skips when the gitignored source books are absent (fresh clone without
    tools/bench-bin books). Writes only under a temp dir — never into
    benchmarks/harness/scratch/ or runs/.
    """
    import subprocess
    import tempfile

    from harness import check_book_disjoint as cbd
    from harness.config import BOOK_8MOVES, BOOK_NOOB

    if not BOOK_8MOVES.is_file() or not BOOK_NOOB.is_file():
        _pytest_skip(
            "source books absent (fresh clone without tools/bench-bin books)"
        )

    before = subprocess.check_output(
        ["git", "status", "--porcelain", "-uall"], cwd=ROOT, text=True
    )
    tracked_before = {
        line[3:].strip().split(" -> ", 1)[-1]
        for line in before.splitlines()
        if line and not line.startswith("??")
    }
    scratch_before = {
        p.resolve()
        for p in (ROOT / "benchmarks" / "harness" / "scratch").glob("**/*")
        if p.is_file()
    } if (ROOT / "benchmarks" / "harness" / "scratch").exists() else set()
    runs_before = {
        p.resolve()
        for p in (ROOT / "benchmarks" / "harness" / "runs").glob("**/*")
        if p.is_file()
    } if (ROOT / "benchmarks" / "harness" / "runs").exists() else set()

    with tempfile.TemporaryDirectory() as td:
        out = pathlib.Path(td) / "book_disjoint_check.json"
        report = cbd.check(out_path=out)
        assert report["disjoint"] is True
        assert not report["primary"].startswith("/")
        assert out.is_file()

    after = subprocess.check_output(
        ["git", "status", "--porcelain", "-uall"], cwd=ROOT, text=True
    )
    tracked_after = {
        line[3:].strip().split(" -> ", 1)[-1]
        for line in after.splitlines()
        if line and not line.startswith("??")
    }
    assert tracked_after == tracked_before
    scratch_after = {
        p.resolve()
        for p in (ROOT / "benchmarks" / "harness" / "scratch").glob("**/*")
        if p.is_file()
    } if (ROOT / "benchmarks" / "harness" / "scratch").exists() else set()
    runs_after = {
        p.resolve()
        for p in (ROOT / "benchmarks" / "harness" / "runs").glob("**/*")
        if p.is_file()
    } if (ROOT / "benchmarks" / "harness" / "runs").exists() else set()
    assert scratch_after == scratch_before
    assert runs_after == runs_before


def test_sigma_forbids_allow_fastchess_sha_mismatch_flag() -> None:
    import run_harness as rh

    p = rh.build_parser()
    sigma = p._subparsers._group_actions[0].choices["measure-sigma-pg"]
    h5 = p._subparsers._group_actions[0].choices["run-h5"]
    ava = p._subparsers._group_actions[0].choices["validate-ava-prime"]
    exp = p._subparsers._group_actions[0].choices["run-exploratory-nelo"]
    sigma_opts = [o for a in sigma._actions for o in a.option_strings]
    h5_opts = [o for a in h5._actions for o in a.option_strings]
    ava_opts = [o for a in ava._actions for o in a.option_strings]
    exp_opts = [o for a in exp._actions for o in a.option_strings]
    assert "--allow-fastchess-sha-mismatch" not in sigma_opts
    assert "--allow-fastchess-sha-mismatch" not in h5_opts
    assert "--allow-fastchess-sha-mismatch" not in ava_opts
    assert "--allow-fastchess-sha-mismatch" in exp_opts
    assert "--min-move-diff-frac" in ava_opts
    assert "--expected-harness-sha" in ava_opts
    assert "--min-move-diff-frac" not in sigma_opts
    # A′ requires the frac + expected-harness-sha; σ does not require frac.
    try:
        p.parse_args(["validate-ava-prime", "--param", "Param_chi", "--perturb-milli", "1"])
        raise AssertionError("expected refuse without --min-move-diff-frac")
    except SystemExit:
        pass


def test_a2_allowlist_accepts_selected_refuses_others() -> None:
    """B1: only a2_result.json selected (Param_mu_n, Δ=3, +) is accepted."""
    from harness.a2_allowlist import require_a2_allowlisted_perturbation

    ok = require_a2_allowlisted_perturbation(
        param="Param_mu_n", perturb_milli=3, catalog_default_milli=40
    )
    assert ok["knob"] == "Param_mu_n"
    assert ok["delta_milli"] == 3
    assert ok["sign"] == 1
    assert ok["candidate_milli"] == 43

    for param, milli in (
        ("Param_mu_n", 1),
        ("Param_mu_n", -1),
        ("Param_mu_n", 2),
        ("Param_mu_n", -3),
        ("Param_chi", 3),
        ("Param_chi", 1),
        ("Param_mu_b", 3),
    ):
        try:
            require_a2_allowlisted_perturbation(
                param=param, perturb_milli=milli, catalog_default_milli=40
            )
            raise AssertionError(f"expected refuse for {param} {milli}")
        except RuntimeError as exc:
            assert "allowlist" in str(exc).lower() or "refuse" in str(exc).lower()


def test_a2_precheck_set_sha_and_gate_role() -> None:
    """M1/ADDITION 13: A′ gate is an active-perturbation check on the 1,500 set."""
    from harness.a2_allowlist import A2_GATE_ROLE, A2_POS_LIST_SHA256, A2_POS_N
    from harness.config import BOOK_NOOB_SHUF, NABLA
    from harness.move_diff import load_a2_precheck_fens

    if not BOOK_NOOB_SHUF.is_file() or not NABLA.is_file():
        _pytest_skip(
            "noob_3moves.epd.shuf or nabla binary absent "
            "(fresh clone without tools/bench-bin books / target/release/nabla)"
        )

    fens, digest = load_a2_precheck_fens()
    assert len(fens) == A2_POS_N == 1500
    assert digest == A2_POS_LIST_SHA256
    assert "active-perturbation check" in A2_GATE_ROLE
    assert "Param_mu_n +3" in A2_GATE_ROLE
    assert "NOT evidence of sensitivity" in A2_GATE_ROLE
    assert "§9.5" in A2_GATE_ROLE


def test_a2_precheck_script_refuses_overwrite() -> None:
    import importlib.util

    path = ROOT / "tools" / "benchmark" / "precheck" / "run_a2_fliprate.py"
    spec = importlib.util.spec_from_file_location("run_a2_fliprate", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        mod._resolve_output_paths(None)
        raise AssertionError("expected refuse overwrite of canonical a2 outputs")
    except SystemExit as exc:
        assert "overwrite" in str(exc).lower()


def test_live_uci_required_for_judging() -> None:
    from harness.tuned import discover_param_catalog

    try:
        discover_param_catalog(
            nabla_bin=pathlib.Path("/no/such/nabla"),
            require_live_uci=True,
        )
        raise AssertionError("expected refuse without live uci")
    except RuntimeError as exc:
        assert "live" in str(exc).lower() or "uci" in str(exc).lower()


def test_sigma_requires_tuned_no_perturb() -> None:
    """S-1 / PL(a): measure-sigma-pg requires --tuned; no --perturb-milli."""
    import run_harness as rh

    p = rh.build_parser()
    try:
        p.parse_args(["measure-sigma-pg"])
        raise AssertionError("expected SystemExit: --tuned required")
    except SystemExit as exc:
        assert exc.code != 0
    ns = p.parse_args(
        [
            "measure-sigma-pg",
            "--tuned",
            "/no/such/tuned.uci",
            "--expected-harness-sha",
            "abc",
        ]
    )
    assert ns.tuned.name.endswith("tuned.uci")
    assert ns.expected_harness_sha == "abc"
    assert not hasattr(ns, "perturb_milli")
    sigma_parser = p._subparsers._group_actions[0].choices["measure-sigma-pg"]
    flat = [o for a in sigma_parser._actions for o in a.option_strings]
    assert "--perturb-milli" not in flat
    assert "--tuned" in flat
    assert "--expected-harness-sha" in flat
    assert "--allow-fastchess-sha-mismatch" not in flat
    h5_parser = p._subparsers._group_actions[0].choices["run-h5"]
    h5_flat = [o for a in h5_parser._actions for o in a.option_strings]
    assert "--tuned" in h5_flat
    assert "--expected-harness-sha" in h5_flat
    assert "--allow-fastchess-sha-mismatch" not in h5_flat
    exp = p._subparsers._group_actions[0].choices["run-exploratory-nelo"]
    exp_flat = [o for a in exp._actions for o in a.option_strings]
    assert "--tuned" in exp_flat
    ava = p._subparsers._group_actions[0].choices["validate-ava-prime"]
    ava_flat = [o for a in ava._actions for o in a.option_strings]
    assert "--param" in ava_flat
    assert "--perturb-milli" in ava_flat
    try:
        p.parse_args(["validate-ava-prime"])
        raise AssertionError("expected refuse: --param/--perturb-milli required")
    except SystemExit:
        pass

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


def test_a2_pin_and_tamper_refusals() -> None:
    """B1 tests (a)–(d): pin, allowlist, and candidate_milli cross-check."""
    import copy
    import tempfile

    from harness.a2_allowlist import (
        A2_RESULT_PATH,
        A2_RESULT_SHA256,
        assert_a2_result_pin,
        cross_check_candidate_milli,
        load_a2_selected,
        require_a2_allowlisted_perturbation,
        sha256_bytes,
    )

    raw = assert_a2_result_pin()
    assert sha256_bytes(raw) == A2_RESULT_SHA256
    assert A2_RESULT_SHA256.startswith("c3fab4aa")
    assert A2_RESULT_SHA256.endswith("7023")
    data = json.loads(raw.decode("utf-8"))

    # (a) selected.delta_milli=2 with matching --perturb-milli 2 → pin refuse.
    tampered_a = copy.deepcopy(data)
    tampered_a["selected"]["delta_milli"] = 2
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump(tampered_a, fh)
        path_a = pathlib.Path(fh.name)
    try:
        try:
            require_a2_allowlisted_perturbation(
                param="Param_mu_n",
                perturb_milli=2,
                catalog_default_milli=40,
                path=path_a,
            )
            raise AssertionError("expected pin refuse for delta_milli=2 tamper")
        except RuntimeError as exc:
            assert "sha256" in str(exc).lower() or "pin" in str(exc).lower() or "mismatch" in str(exc).lower()
    finally:
        path_a.unlink(missing_ok=True)

    # (b) selected.knob=Param_m_n_mg with matching CLI → pin refuse.
    tampered_b = copy.deepcopy(data)
    tampered_b["selected"]["knob"] = "Param_m_n_mg"
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump(tampered_b, fh)
        path_b = pathlib.Path(fh.name)
    try:
        try:
            require_a2_allowlisted_perturbation(
                param="Param_m_n_mg",
                perturb_milli=3,
                catalog_default_milli=40,
                path=path_b,
            )
            raise AssertionError("expected pin refuse for knob tamper")
        except RuntimeError as exc:
            assert "sha256" in str(exc).lower() or "mismatch" in str(exc).lower()
    finally:
        path_b.unlink(missing_ok=True)

    # (c) consistent tamper of knob+delta+candidate still refused by hash pin.
    tampered_c = copy.deepcopy(data)
    tampered_c["selected"]["knob"] = "Param_m_n_mg"
    tampered_c["selected"]["delta_milli"] = 2
    tampered_c["selected"]["candidate_milli"] = 42
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump(tampered_c, fh)
        path_c = pathlib.Path(fh.name)
    try:
        try:
            require_a2_allowlisted_perturbation(
                param="Param_m_n_mg",
                perturb_milli=2,
                catalog_default_milli=40,
                path=path_c,
            )
            raise AssertionError("expected pin refuse for consistent tamper")
        except RuntimeError as exc:
            assert "sha256" in str(exc).lower() or "mismatch" in str(exc).lower()
    finally:
        path_c.unlink(missing_ok=True)

    # (d) wrong candidate_milli with untouched pin path → cross-check refuse.
    sel = load_a2_selected(A2_RESULT_PATH)
    bad = dict(sel)
    bad["candidate_milli"] = int(sel["candidate_milli"]) + 1
    try:
        cross_check_candidate_milli(bad, catalog_default_milli=40)
        raise AssertionError("expected candidate_milli cross-check refuse")
    except RuntimeError as exc:
        assert "candidate_milli" in str(exc).lower()
    # Sanity: correct value passes.
    cross_check_candidate_milli(sel, catalog_default_milli=40)


def test_ava_prime_refuses_dirty_tree_and_missing_expected_sha() -> None:
    """B1 test (e): A′ refuses dirty tree and without --expected-harness-sha."""
    import run_harness as rh

    p = rh.build_parser()
    try:
        p.parse_args(
            [
                "validate-ava-prime",
                "--param",
                "Param_mu_n",
                "--perturb-milli",
                "3",
                "--min-move-diff-frac",
                "0.02",
            ]
        )
        raise AssertionError("expected refuse without --expected-harness-sha")
    except SystemExit:
        pass

    try:
        rh._require_clean_pinned_tree(None)
        raise AssertionError("expected refuse for missing expected sha")
    except SystemExit as exc:
        assert "expected-harness-sha" in str(exc)

    orig = rh._harness_tree_dirty
    rh._harness_tree_dirty = lambda: (True, [" M README.md"])
    try:
        try:
            rh._require_clean_pinned_tree("deadbeef" * 5)
            raise AssertionError("expected refuse on dirty tree")
        except SystemExit as exc:
            msg = str(exc).lower()
            assert "dirty" in msg or "expected" in msg or "deadbeef" in msg
    finally:
        rh._harness_tree_dirty = orig


def _tracked_porcelain() -> list[str]:
    import subprocess

    out = subprocess.check_output(
        ["git", "status", "--porcelain", "-uall"], cwd=ROOT, text=True
    )
    # Any modified/staged/deleted tracked path (not untracked ??).
    return [ln for ln in out.splitlines() if ln and not ln.startswith("??")]


def test_finalize_run_outcome_pass_fail_pass_and_fail_pass_fail() -> None:
    """N1: A′/σ pass↔fail keep last outcome; all writes under tmp (no harness dirt)."""
    import tempfile

    import run_harness as rh
    import harness.config as cfg
    from harness.a2_allowlist import prefer_result_json
    from harness.match import finalize_run_outcome, path_is_git_tracked

    before = _tracked_porcelain()

    with tempfile.TemporaryDirectory() as td:
        base = pathlib.Path(td)
        run_dir = base / "runs"
        art_root = base / "artifacts"
        art = art_root / "sigma_pg_L1"
        run_dir.mkdir()
        art.mkdir(parents=True)

        def sequence(stem: str, d: pathlib.Path, order: list[bool]) -> None:
            for i, usable in enumerate(order):
                body = json.dumps({"usable": usable, "seq": i, "stem": stem}) + "\n"
                finalize_run_outcome(stem, d, usable=usable, body=body)
                cur = prefer_result_json(d, stem)
                assert cur is not None
                data = json.loads(cur.read_text(encoding="utf-8"))
                assert data["usable"] is usable and data["seq"] == i
                if usable:
                    assert (d / f"{stem}.json").is_file()
                    assert not (d / f"{stem}.INVALID.json").is_file()
                else:
                    assert (d / f"{stem}.INVALID.json").is_file()
                    assert not (d / f"{stem}.json").is_file()
                assert len(list(d.glob(f"{stem}.superseded-*.json"))) >= i

        sequence("ava_prime_L1", run_dir, [True, False, True])
        sequence("ava_prime_L1b", run_dir, [False, True, False])

        # Patch live σ writers onto tmp dirs (never touch benchmarks/harness/).
        old_run, old_art = cfg.RUN_DIR, cfg.ART_DIR
        cfg.RUN_DIR = run_dir
        cfg.ART_DIR = art_root
        rh.RUN_DIR = run_dir
        rh.ART_DIR = art_root
        try:
            for order in ([True, False, True], [False, True, False]):
                for i, usable in enumerate(order):
                    if usable:
                        rh._write_sigma_usable(
                            {
                                "usable": True,
                                "stand_in": False,
                                "not_for_N": False,
                                "sigma_pg": 0.12,
                                "seq": i,
                                "ptnml": [10, 0, 480, 0, 10],
                                "occupied_ptnml_bins": 3,
                            }
                        )
                    else:
                        rh._write_sigma_invalid(
                            "fixture all-draws",
                            extra={
                                "ptnml": [0, 0, 500, 0, 0],
                                "sigma_pg": 0.0,
                                "occupied_ptnml_bins": 1,
                                "seq": i,
                            },
                        )
                    cur = prefer_result_json(run_dir, "sigma_pg_L1")
                    assert cur is not None
                    data = json.loads(cur.read_text(encoding="utf-8"))
                    assert data.get("usable") is usable and data.get("seq") == i
                    assert (art / ("sigma_pg_L1.json" if usable else "sigma_pg_L1.INVALID.json")).is_file()

            # recompute while RUN_DIR/ART_DIR still point at this tmp tree (L4).
            p = rh.build_parser()
            good = run_dir / "sigma_pg_L1.json"
            good.write_text(
                json.dumps(
                    {
                        "usable": True,
                        "stand_in": False,
                        "not_for_N": False,
                        "sigma_pg": 0.12,
                    }
                ),
                encoding="utf-8",
            )
            rh.cmd_recompute_h5_p90(
                p.parse_args(["recompute-h5-p90", "--from-json", str(good)])
            )
            try:
                rh.cmd_recompute_h5_p90(
                    p.parse_args(
                        [
                            "recompute-h5-p90",
                            "--from-json",
                            str(run_dir / "sigma_pg_L1.superseded-x.json"),
                        ]
                    )
                )
                raise AssertionError("expected refuse superseded")
            except SystemExit as exc:
                assert "superseded" in str(exc).lower()
            try:
                rh.cmd_recompute_h5_p90(
                    p.parse_args(
                        ["recompute-h5-p90", "--from-json", str(run_dir / "other.json")]
                    )
                )
                raise AssertionError("expected refuse non-canonical")
            except SystemExit as exc:
                assert (
                    "canonical" in str(exc).lower()
                    or "non-canonical" in str(exc).lower()
                )

            # L4: refuse canonical name outside RUN_DIR / artifacts/sigma_pg_L1/.
            with tempfile.TemporaryDirectory() as other_td:
                outsider = pathlib.Path(other_td) / "sigma_pg_L1.json"
                outsider.write_text(good.read_text(encoding="utf-8"), encoding="utf-8")
                try:
                    rh.cmd_recompute_h5_p90(
                        p.parse_args(["recompute-h5-p90", "--from-json", str(outsider)])
                    )
                    raise AssertionError("expected refuse non-canonical directory")
                except SystemExit as exc:
                    msg = str(exc).lower()
                    assert "run_dir" in msg or "artifacts" in msg or "parent" in msg

            # Canonical under artifacts/sigma_pg_L1/ is allowed.
            art_sigma = art / "sigma_pg_L1.json"
            art_sigma.parent.mkdir(parents=True, exist_ok=True)
            art_sigma.write_text(good.read_text(encoding="utf-8"), encoding="utf-8")
            rh.cmd_recompute_h5_p90(
                p.parse_args(["recompute-h5-p90", "--from-json", str(art_sigma)])
            )
        finally:
            cfg.RUN_DIR, cfg.ART_DIR = old_run, old_art
            rh.RUN_DIR, rh.ART_DIR = old_run, old_art

    after = _tracked_porcelain()
    assert after == before, f"tracked dirty delta: before={before} after={after}"
    assert path_is_git_tracked(ROOT / "benchmarks" / "harness" / "ava_prime_L1.json")


def test_refuse_write_tracked_stand_in() -> None:
    """N1: finalize must refuse to rewrite a committed stand-in path."""
    from harness.match import finalize_run_outcome, path_is_git_tracked

    tracked = ROOT / "benchmarks" / "harness" / "ava_prime_L1.json"
    try:
        finalize_run_outcome(
            "ava_prime_L1",
            ROOT / "benchmarks" / "harness",
            usable=True,
            body='{"usable":true}\n',
        )
        raise AssertionError("expected refuse tracked write")
    except RuntimeError as exc:
        assert "tracked" in str(exc).lower()
    assert tracked.is_file()
    assert path_is_git_tracked(tracked)


def test_sigma_command_path_good_bad_good(tmp_path: pathlib.Path | None = None) -> None:
    """σ good→bad→good through cmd_measure_sigma_pg (stubbed match); both live dirs."""
    import argparse
    import tempfile

    import run_harness as rh
    import harness.config as cfg
    from harness.a2_allowlist import prefer_result_json

    before = _tracked_porcelain()
    with tempfile.TemporaryDirectory() as td:
        base = pathlib.Path(td)
        run_dir = base / "runs"
        art_root = base / "artifacts"
        run_dir.mkdir()
        art_root.mkdir()
        old_run, old_art = cfg.RUN_DIR, cfg.ART_DIR
        cfg.RUN_DIR = run_dir
        cfg.ART_DIR = art_root
        rh.RUN_DIR = run_dir
        rh.ART_DIR = art_root

        seq = {"i": 0}
        # good, all-draws bad, good again
        plans = [
            {"usable": True, "ptnml": [10, 0, 480, 0, 10], "sigma": 0.12},
            {"usable": True, "ptnml": [0, 0, 500, 0, 0], "sigma": 0.0},
            {"usable": True, "ptnml": [20, 0, 460, 0, 20], "sigma": 0.15},
        ]

        def fake_run_match(**kwargs):  # noqa: ANN003
            plan = plans[seq["i"]]
            seq["i"] += 1
            return {
                "usable": plan["usable"],
                "gsprt": {"ptnml": plan["ptnml"], "wins": 0, "losses": 0, "draws": 1000},
                "structural": {"passed": True},
                "book_sha256": "0" * 64,
                "binary_sha256": "0" * 64,
                "param_hash_by_engine": {},
            }

        stubs = {
            "_require_clean_pinned_tree": lambda _sha: {
                "harness_commit_sha": "abc",
                "harness_tree_dirty": False,
                "harness_dirty_paths_sample": [],
                "harness_commit_expected_pin": "abc",
                "harness_commit_matches_pin": True,
            },
            "_load_tuned_validated": lambda _p: {"Param_mu_n": 41},
            "_ensure_nabla": lambda: None,
            "_ensure_shuffles": lambda: None,
            "_param_hash": lambda: "baselinehash",
        }
        saved = {k: getattr(rh, k) for k in stubs}
        for k, v in stubs.items():
            setattr(rh, k, v)
        saved_run = rh.run_match
        saved_md = rh.measure_move_diff_frac
        saved_ph = rh.param_hash_for_options
        saved_req = rh.require_fastchess_183
        saved_lock = rh.load_shuffle_lock
        saved_check = __import__("subprocess").check_call
        rh.run_match = fake_run_match
        rh.measure_move_diff_frac = lambda **_k: {
            "move_diff_frac": 0.1,
            "move_diff_n": 1,
            "move_diff_sample_n": 10,
        }
        rh.param_hash_for_options = lambda *_a, **_k: "tunedhash"
        rh.require_fastchess_183 = lambda **_k: {
            "fastchess_version": "1.8.3",
            "fastchess_sha256_ok": True,
        }
        rh.load_shuffle_lock = lambda: {
            "books": {"8moves_v3": {"shuffled_sha256": "0" * 64}}
        }
        import subprocess as sp

        sp.check_call = lambda *_a, **_k: 0
        try:
            ns = argparse.Namespace(
                tuned=pathlib.Path("/tmp/fake_tuned.uci"),
                expected_harness_sha="abc",
                level=1,
            )
            # 1) good
            rh.cmd_measure_sigma_pg(ns)
            assert (run_dir / "sigma_pg_L1.json").is_file()
            assert (art_root / "sigma_pg_L1" / "sigma_pg_L1.json").is_file()
            # 2) bad (all-draws) → INVALID, supersedes good
            try:
                rh.cmd_measure_sigma_pg(ns)
                raise AssertionError("expected SystemExit on all-draws σ")
            except SystemExit:
                pass
            assert (run_dir / "sigma_pg_L1.INVALID.json").is_file()
            assert not (run_dir / "sigma_pg_L1.json").is_file()
            assert (art_root / "sigma_pg_L1" / "sigma_pg_L1.INVALID.json").is_file()
            assert not (art_root / "sigma_pg_L1" / "sigma_pg_L1.json").is_file()
            assert list(run_dir.glob("sigma_pg_L1.superseded-*.json"))
            assert list((art_root / "sigma_pg_L1").glob("sigma_pg_L1.superseded-*.json"))
            # 3) good again → success, supersedes INVALID
            rh.cmd_measure_sigma_pg(ns)
            cur = prefer_result_json(run_dir, "sigma_pg_L1")
            assert cur is not None and cur.name == "sigma_pg_L1.json"
            assert json.loads(cur.read_text())["usable"] is True
            assert (art_root / "sigma_pg_L1" / "sigma_pg_L1.json").is_file()
            assert not (run_dir / "sigma_pg_L1.INVALID.json").is_file()
        finally:
            os.environ.pop("NABLA_BENCH_PHASE", None)
            for k, v in saved.items():
                setattr(rh, k, v)
            rh.run_match = saved_run
            rh.measure_move_diff_frac = saved_md
            rh.param_hash_for_options = saved_ph
            rh.require_fastchess_183 = saved_req
            rh.load_shuffle_lock = saved_lock
            sp.check_call = saved_check
            cfg.RUN_DIR, cfg.ART_DIR = old_run, old_art
            rh.RUN_DIR, rh.ART_DIR = old_run, old_art

    assert _tracked_porcelain() == before


def test_sprt_s1_cap_disagreement_and_stop_parser() -> None:
    """S1 3d/3e/3g: cap inconclusive, LLR disagreement INVALID, anchored stop parser."""
    from harness.match import (
        SPRT_LLR_DISAGREE_TOL,
        parse_fastchess_sprt,
        resolve_sprt_verdict,
    )

    lower = math.log(0.05 / (1.0 - 0.05))
    upper = math.log((1.0 - 0.05) / 0.05)

    # --- NaN/inf LLR → INVALID (NaN smoke does not settle 3d) ---
    nan_stdout = (
        ROOT / "tools/benchmark/smoke/sprt_cap_evidence/sprt_cap.stdout.txt"
    ).read_text(encoding="utf-8")
    parsed_nan = parse_fastchess_sprt(nan_stdout)
    assert parsed_nan["fastchess_verdict"] is None
    assert parsed_nan["fastchess_llr"] != parsed_nan["fastchess_llr"]  # NaN
    nan_v = resolve_sprt_verdict(
        fastchess_verdict=None,
        fastchess_llr=float("nan"),
        harness_llr=float("nan"),
        games=4,
        max_games=4,
        lower_bound=lower,
        upper_bound=upper,
        confirmatory=True,
    )
    assert nan_v["decision"] == "invalid_run"
    assert nan_v["force_invalid"] is True
    assert nan_v["stopped_reason"] == "sprt_llr_nonfinite_error"

    inf_v = resolve_sprt_verdict(
        fastchess_verdict="accept_h1",
        fastchess_llr=2.95,
        harness_llr=float("inf"),
        games=100,
        max_games=1000,
        lower_bound=lower,
        upper_bound=upper,
    )
    assert inf_v["force_invalid"] is True
    assert inf_v["stopped_reason"] == "sprt_llr_nonfinite_error"

    # --- 3d: finite mid-band cap stdout → inconclusive; no stop line ---
    fin_stdout = (
        ROOT / "tools/benchmark/smoke/sprt_cap_evidence/sprt_cap_finite.stdout.txt"
    ).read_text(encoding="utf-8")
    parsed_fin = parse_fastchess_sprt(fin_stdout)
    assert parsed_fin["fastchess_verdict"] is None
    assert "completed - H0 was accepted" not in fin_stdout
    assert "completed - H1 was accepted" not in fin_stdout
    assert abs(parsed_fin["fastchess_llr"] - (-0.42)) < 1e-9
    # Bounds from the finite smoke (logistic α=0.00625 β=0.05): ≈(-2.99, 5.02)
    smoke_lower = math.log(0.05 / (1.0 - 0.00625))
    smoke_upper = math.log((1.0 - 0.05) / 0.00625)
    cap = resolve_sprt_verdict(
        fastchess_verdict=None,
        fastchess_llr=-0.42,
        harness_llr=-0.42,
        games=32,
        max_games=32,
        lower_bound=smoke_lower,
        upper_bound=smoke_upper,
        confirmatory=True,
    )
    assert cap["decision"] == "inconclusive"
    assert cap["stopped_reason"] == "truncate_inconclusive"
    assert cap["force_invalid"] is False
    assert smoke_lower < -0.42 < smoke_upper

    # --- M1: stop-vs-exact / ΔLLR / stop-at-cap run BEFORE the cap branch ---
    from harness.match import SPRT_DELTA_LLR_ERROR, SPRT_STOP_VS_EXACT_ERROR

    # Cap + H1 stop + exact LLR −116.8 → INVALID via ΔLLR (fires before stop-at-cap).
    m1_stop_disagree = resolve_sprt_verdict(
        fastchess_verdict="accept_h1",
        fastchess_llr=2.95,
        harness_llr=-116.8,
        games=1000,
        max_games=1000,
        lower_bound=lower,
        upper_bound=upper,
        confirmatory=True,
    )
    assert m1_stop_disagree["decision"] == "invalid_run"
    assert m1_stop_disagree["force_invalid"] is True
    assert m1_stop_disagree["sprt_at_cap"] is True
    assert m1_stop_disagree["stopped_reason"] == SPRT_DELTA_LLR_ERROR

    # Cap + large ΔLLR alone (no stop) → INVALID (flagged, not silent continue).
    m1_dllr = resolve_sprt_verdict(
        fastchess_verdict=None,
        fastchess_llr=2.95,
        harness_llr=-116.8,
        games=1000,
        max_games=1000,
        lower_bound=lower,
        upper_bound=upper,
    )
    assert m1_dllr["decision"] == "invalid_run"
    assert m1_dllr["force_invalid"] is True
    assert m1_dllr["llr_disagreement_flag"] is True
    assert m1_dllr["stopped_reason"] == SPRT_DELTA_LLR_ERROR
    assert m1_dllr["stopped_reason"] != SPRT_STOP_VS_EXACT_ERROR

    # Cap + any stop line is anomalous → INVALID (even if LLRs agree mid-band).
    m1_stop_at_cap = resolve_sprt_verdict(
        fastchess_verdict="accept_h1",
        fastchess_llr=-0.5,
        harness_llr=-0.5,
        games=1000,
        max_games=1000,
        lower_bound=lower,
        upper_bound=upper,
        confirmatory=True,
    )
    assert m1_stop_at_cap["decision"] == "invalid_run"
    assert m1_stop_at_cap["force_invalid"] is True
    assert m1_stop_at_cap["stopped_reason"] == "sprt_stop_at_cap_error"

    # Cap with exact LLR past the upper bound (no stop) → accept_h1 from exact LLR.
    cap_h1 = resolve_sprt_verdict(
        fastchess_verdict=None,
        fastchess_llr=None,
        harness_llr=upper + 0.01,
        games=1000,
        max_games=1000,
        lower_bound=lower,
        upper_bound=upper,
    )
    assert cap_h1["decision"] == "accept_h1"
    assert cap_h1["stopped_reason"] == "cap_exact_llr_accept_h1"

    # --- overshoot within tol: follow fastchess H1 (before cap) ---
    harness_llr = upper - 5e-4
    fc_llr = upper + 1e-4
    ok = resolve_sprt_verdict(
        fastchess_verdict="accept_h1",
        fastchess_llr=fc_llr,
        harness_llr=harness_llr,
        games=400,
        max_games=20_000,
        lower_bound=lower,
        upper_bound=upper,
        confirmatory=True,
    )
    assert ok["decision"] == "accept_h1"
    assert ok["force_invalid"] is False
    assert abs(fc_llr - harness_llr) < SPRT_LLR_DISAGREE_TOL

    # --- 3e: fc H1 but exact LLR deeply disagreeing (before cap) → INVALID ---
    bad = resolve_sprt_verdict(
        fastchess_verdict="accept_h1",
        fastchess_llr=2.95,
        harness_llr=-116.8,
        games=400,
        max_games=20_000,
        lower_bound=lower,
        upper_bound=upper,
        confirmatory=True,
    )
    assert bad["decision"] == "invalid_run"
    assert bad["force_invalid"] is True
    assert bad["llr_disagreement_flag"] is True
    assert "disagree" in bad["invalid_reason"].lower() or "below" in bad["invalid_reason"].lower()

    # --- Live stop line from real fastchess smoke ---
    live_path = (
        ROOT / "tools/benchmark/smoke/sprt_cap_evidence/sprt_stop_early.stdout.txt"
    )
    live_txt = live_path.read_text(encoding="utf-8")
    assert "SPRT ([0.00, 50.00]) completed - H0 was accepted" in live_txt
    live_parsed = parse_fastchess_sprt(live_txt)
    assert live_parsed["fastchess_verdict"] == "accept_h0"
    assert live_parsed["fastchess_stop_conflict"] is False
    assert abs(live_parsed["fastchess_llr"] - (-1.39)) < 1e-9
    live_lower = math.log(0.2 / (1.0 - 0.2))
    live_upper = math.log((1.0 - 0.2) / 0.2)
    live_v = resolve_sprt_verdict(
        fastchess_verdict=live_parsed["fastchess_verdict"],
        fastchess_llr=live_parsed["fastchess_llr"],
        harness_llr=-1.39,
        games=18,
        max_games=64,
        lower_bound=live_lower,
        upper_bound=live_upper,
    )
    assert live_v["decision"] == "accept_h0"
    assert live_v["force_invalid"] is False
    assert live_v["stopped_reason"] == "sprt_accept_h0"

    # --- 3g: anchored stop line; ignore engine / info-string noise ---
    real_stop = (
        "LLR: 2.95 (100.3%) (-2.94, 2.94) [0.00, 5.00]\n"
        "SPRT ([0.00, 5.00]) completed - H1 was accepted\n"
        "Finished match\n"
    )
    p = parse_fastchess_sprt(real_stop)
    assert p["fastchess_verdict"] == "accept_h1"
    assert abs(p["fastchess_llr"] - 2.95) < 1e-9

    noisy = (
        "Nabla-A ---> info string H1 was accepted by mistake\n"
        "Nabla-B <--- position startpos\n"
        "LLR: -0.26 (-8.8%) (-2.94, 2.94) [0.00, 5.00]\n"
        "Finished match\n"
    )
    p_noise = parse_fastchess_sprt(noisy)
    assert p_noise["fastchess_verdict"] is None
    assert abs(p_noise["fastchess_llr"] - (-0.26)) < 1e-9

    # Bare " - H1 was accepted" fragment is NOT enough (must be full SPRT completed line).
    bare = " - H1 was accepted\nLLR: 1.00 (10.0%) (-2.94, 2.94) [0.00, 5.00]\n"
    assert parse_fastchess_sprt(bare)["fastchess_verdict"] is None

    conflict_txt = (
        "SPRT ([0.00, 5.00]) completed - H1 was accepted\n"
        "SPRT ([0.00, 5.00]) completed - H0 was accepted\n"
    )
    p_conflict = parse_fastchess_sprt(conflict_txt)
    assert p_conflict["fastchess_stop_conflict"] is True
    assert p_conflict["fastchess_verdict"] is None
    conflict = resolve_sprt_verdict(
        fastchess_verdict=None,
        fastchess_llr=2.0,
        harness_llr=2.0,
        games=100,
        max_games=1000,
        lower_bound=lower,
        upper_bound=upper,
        stop_conflict=True,
    )
    assert conflict["decision"] == "invalid_run"
    assert conflict["force_invalid"] is True
    assert conflict["stopped_reason"] == "sprt_stop_conflict_error"

    # continue before cap still ERROR
    early = resolve_sprt_verdict(
        fastchess_verdict=None,
        fastchess_llr=0.1,
        harness_llr=0.1,
        games=100,
        max_games=1000,
        lower_bound=lower,
        upper_bound=upper,
    )
    assert early["force_invalid"] is True
    assert early["stopped_reason"] == "sprt_continue_before_cap_error"


def test_sprt_forced_invalid_keeps_existing_error_reason() -> None:
    """L1: do not relabel every SPRT INVALID as sprt_continue_before_cap_error.

    Exercises the real run_match post-resolve path with stubbed inject output
    (not an inline reimplementation of the if-statement).
    """
    import tempfile

    from harness.config import EngineConfig
    from harness.match import run_match

    td = pathlib.Path(tempfile.mkdtemp())
    book = td / "book.pgn"
    book.write_text(
        '[Event "o1"]\n[Result "*"]\n\n1. e4 e5 *\n\n'
        '[Event "o2"]\n[Result "*"]\n\n1. d4 d5 *\n',
        encoding="utf-8",
    )
    # NaN LLR + stop conflict-free; force_invalid via nonfinite → sprt_llr_nonfinite_error.
    # Label is not sigma_pg so the SPRT gate applies.
    stdout = (
        "Games: 2, Wins: 1, Losses: 1, Draws: 0, Points: 1.0 (50.00 %)\n"
        "Ptnml(0-2): [0, 1, 0, 1, 0], WL/DD Ratio: 1.00\n"
        "LLR: -nan (nan%) (-2.94, 2.94) [-1000.00, 1000.00]\n"
        "Finished match\n"
    )
    eng_a = EngineConfig(name="Nabla-A", kind="nabla", options={"Level": 1})
    eng_b = EngineConfig(name="Nabla-B", kind="nabla", options={"Level": 1})
    log = "\n".join(
        [
            "0 Nabla-A <--- position startpos",
            "0 Nabla-A <--- go nodes 1000000000",
            _tel_line("Nabla-A", 1, "aaaaaaaaaaaaaaaa"),
            "0 Nabla-A ---> bestmove e2e4",
            "0 Nabla-B <--- position startpos moves e2e4",
            "0 Nabla-B <--- go nodes 1000000000",
            _tel_line("Nabla-B", 1, "bbbbbbbbbbbbbbbb"),
            "0 Nabla-B ---> bestmove e7e5",
        ]
    )
    r = run_match(
        tag="l1_keep_error_reason",
        eng_a=eng_a,
        eng_b=eng_b,
        level=1,
        book=book,
        seed=1,
        rounds=1,
        elo0=-1000,
        elo1=1000,
        alpha=0.05,
        beta=0.05,
        elo_model="normalized",
        label="l1_keep_error",
        opening_order="sequential",
        confirmatory=False,
        expected_param_hash="aaaaaaaaaaaaaaaa",
        expected_hashes_by_engine={
            "Nabla-A": "aaaaaaaaaaaaaaaa",
            "Nabla-B": "bbbbbbbbbbbbbbbb",
        },
        do_replay=False,
        abort_on_structural_fail=False,
        write_summary_json=False,
        inject={"stdout": stdout, "pgn": "", "log": log},
    )
    assert r["gsprt"]["stopped_reason"] == "sprt_llr_nonfinite_error"
    assert r["gsprt"]["stopped_reason"] != "sprt_continue_before_cap_error"
    assert r["usable"] is False


def test_at_cap_boundary_games_max_minus_2_minus_1_and_max() -> None:
    """at_cap is games >= max_games (not max_games-1); prove with stop/continue."""
    from harness.match import resolve_sprt_verdict

    lower = math.log(0.05 / 0.95)
    upper = math.log(0.95 / 0.05)
    max_games = 100

    # games = max_games - 2: NOT at cap → validated H1 stop is accept_h1.
    pre = resolve_sprt_verdict(
        fastchess_verdict="accept_h1",
        fastchess_llr=upper + 0.01,
        harness_llr=upper + 0.01,
        games=max_games - 2,
        max_games=max_games,
        lower_bound=lower,
        upper_bound=upper,
    )
    assert pre["sprt_at_cap"] is False
    assert pre["decision"] == "accept_h1"
    assert pre["force_invalid"] is False

    # games = max_games - 1: still NOT at cap (the −1 quirk is rejected).
    almost = resolve_sprt_verdict(
        fastchess_verdict="accept_h1",
        fastchess_llr=upper + 0.01,
        harness_llr=upper + 0.01,
        games=max_games - 1,
        max_games=max_games,
        lower_bound=lower,
        upper_bound=upper,
    )
    assert almost["sprt_at_cap"] is False
    assert almost["decision"] == "accept_h1"

    # games = max_games: at cap; stop line is anomalous → INVALID.
    at = resolve_sprt_verdict(
        fastchess_verdict="accept_h1",
        fastchess_llr=-0.5,
        harness_llr=-0.5,
        games=max_games,
        max_games=max_games,
        lower_bound=lower,
        upper_bound=upper,
    )
    assert at["sprt_at_cap"] is True
    assert at["decision"] == "invalid_run"
    assert at["stopped_reason"] == "sprt_stop_at_cap_error"

    # games = max_games, no stop, mid LLR → inconclusive (matches sprt_cap_finite).
    mid = resolve_sprt_verdict(
        fastchess_verdict=None,
        fastchess_llr=-0.42,
        harness_llr=-0.42,
        games=32,
        max_games=32,
        lower_bound=-2.99,
        upper_bound=5.02,
    )
    assert mid["sprt_at_cap"] is True
    assert mid["decision"] == "inconclusive"


def test_sigma_nan_llr_usable_via_real_cmd_measure_sigma_pg() -> None:
    """X1: σ with NaN LLR (wide elo±1000) stays usable through real cmd_measure_sigma_pg.

    Uses real run_match (inject for fastchess stdout), not a stubbed run_match.
    """
    import argparse
    import tempfile

    import run_harness as rh
    import harness.config as cfg
    from harness.config import EngineConfig
    from harness.match import run_match as real_run_match

    before_runs = set()
    live_runs = ROOT / "benchmarks" / "harness" / "runs"
    if live_runs.exists():
        before_runs = {p.resolve() for p in live_runs.glob("*") if p.is_file()}

    with tempfile.TemporaryDirectory() as td:
        base = pathlib.Path(td)
        run_dir = base / "runs"
        art_root = base / "artifacts"
        run_dir.mkdir()
        art_root.mkdir()
        book = base / "book.pgn"
        book.write_text(
            "".join(
                f'[Event "o{i}"]\n[Result "*"]\n\n1. e4 e5 *\n\n' for i in range(4)
            ),
            encoding="utf-8",
        )
        # Spread OK (≥2 bins, σ>0, ≥500 pairs) but LLR NaN under wide bounds —
        # σ must stay usable (SPRT gate exempt).
        stdout = (
            "Games: 1000, Wins: 20, Losses: 20, Draws: 960, Points: 500.0 (50.00 %)\n"
            "Ptnml(0-2): [10, 0, 480, 0, 10], WL/DD Ratio: 1.00\n"
            "LLR: -nan (nan%) (-2.94, 2.94) [-1000.00, 1000.00]\n"
            "Finished match\n"
        )
        # param_hash must be hex for ENGINE_TELEMETRY_RE ([0-9a-f]+).
        ph_base = "aaaaaaaaaaaaaaaa"
        ph_tuned = "bbbbbbbbbbbbbbbb"
        log = "\n".join(
            [
                "0 Nabla-L1-baseline <--- position startpos",
                "0 Nabla-L1-baseline <--- go nodes 1000000000",
                _tel_line("Nabla-L1-baseline", 1, ph_base),
                "0 Nabla-L1-baseline ---> bestmove e2e4",
                "0 Nabla-L1-tuned <--- position startpos moves e2e4",
                "0 Nabla-L1-tuned <--- go nodes 1000000000",
                _tel_line("Nabla-L1-tuned", 1, ph_tuned),
                "0 Nabla-L1-tuned ---> bestmove e7e5",
            ]
        )

        def run_match_injected(**kwargs):  # noqa: ANN003
            kwargs = dict(kwargs)
            kwargs["book"] = book
            kwargs["rounds"] = 2
            kwargs["do_replay"] = False
            kwargs["abort_on_structural_fail"] = False
            kwargs["require_fastchess_183_gate"] = False
            kwargs["write_summary_json"] = False
            kwargs["inject"] = {"stdout": stdout, "pgn": "", "log": log}
            # Inject stand-in must not count as a registered export (PL C).
            kwargs["registered"] = False
            # Ensure engines match telemetry names/hashes from inject.
            kwargs["eng_a"] = EngineConfig(
                name="Nabla-L1-baseline", kind="nabla", options={"Level": 1}
            )
            kwargs["eng_b"] = EngineConfig(
                name="Nabla-L1-tuned",
                kind="nabla",
                options={"Level": 1, "Param_mu_n": 41},
            )
            kwargs["expected_param_hash"] = ph_base
            kwargs["expected_hashes_by_engine"] = {
                "Nabla-L1-baseline": ph_base,
                "Nabla-L1-tuned": ph_tuned,
            }
            return real_run_match(**kwargs)

        old = (cfg.RUN_DIR, cfg.ART_DIR, rh.RUN_DIR, rh.ART_DIR)
        cfg.RUN_DIR = rh.RUN_DIR = run_dir
        cfg.ART_DIR = rh.ART_DIR = art_root
        stubs = {
            "_require_clean_pinned_tree": lambda _sha: {
                "harness_commit_sha": "abc",
                "harness_tree_dirty": False,
                "harness_dirty_paths_sample": [],
                "harness_commit_expected_pin": "abc",
                "harness_commit_matches_pin": True,
            },
            "_load_tuned_validated": lambda _p: {"Param_mu_n": 41},
            "_ensure_nabla": lambda: None,
            "_ensure_shuffles": lambda: None,
            "_param_hash": lambda: ph_base,
        }
        saved = {k: getattr(rh, k) for k in stubs}
        for k, v in stubs.items():
            setattr(rh, k, v)
        saved_run = rh.run_match
        saved_md = rh.measure_move_diff_frac
        saved_ph = rh.param_hash_for_options
        saved_req = rh.require_fastchess_183
        saved_lock = rh.load_shuffle_lock
        import subprocess as sp

        saved_check = sp.check_call
        rh.run_match = run_match_injected
        rh.measure_move_diff_frac = lambda **_k: {
            "move_diff_frac": 0.1,
            "move_diff_n": 1,
            "move_diff_sample_n": 10,
        }
        rh.param_hash_for_options = lambda *_a, **_k: ph_tuned
        rh.require_fastchess_183 = lambda **_k: {
            "fastchess_version": "1.8.3",
            "fastchess_sha256_ok": True,
        }
        rh.load_shuffle_lock = lambda: {
            "books": {"8moves_v3": {"shuffled_sha256": "0" * 64}}
        }
        sp.check_call = lambda *_a, **_k: 0
        try:
            rh.cmd_measure_sigma_pg(
                argparse.Namespace(
                    tuned=pathlib.Path("/tmp/fake_tuned.uci"),
                    expected_harness_sha="abc",
                    level=1,
                )
            )
            out = run_dir / "sigma_pg_L1.json"
            assert out.is_file(), "usable σ JSON missing"
            data = json.loads(out.read_text(encoding="utf-8"))
            assert data.get("usable") is True
            assert data.get("sigma_pg", 0) > 0
            assert data.get("occupied_ptnml_bins", 0) >= 2
            assert not (run_dir / "sigma_pg_L1.INVALID.json").exists()
            # Export meta must land in the σ result JSON (V33-32 / low).
            assert "pgn" in data
        finally:
            os.environ.pop("NABLA_BENCH_PHASE", None)
            rh.run_match = saved_run
            rh.measure_move_diff_frac = saved_md
            rh.param_hash_for_options = saved_ph
            rh.require_fastchess_183 = saved_req
            rh.load_shuffle_lock = saved_lock
            sp.check_call = saved_check
            for k, v in saved.items():
                setattr(rh, k, v)
            cfg.RUN_DIR, cfg.ART_DIR, rh.RUN_DIR, rh.ART_DIR = old

    if live_runs.exists():
        after_runs = {p.resolve() for p in live_runs.glob("*") if p.is_file()}
        assert after_runs == before_runs


def test_sigma_forfeit_exception_invalidates_current() -> None:
    """G-B: good → run_match exception → current σ is INVALID → good again."""
    import argparse
    import tempfile

    import run_harness as rh
    import harness.config as cfg
    from harness.a2_allowlist import prefer_result_json

    with tempfile.TemporaryDirectory() as td:
        base = pathlib.Path(td)
        run_dir = base / "runs"
        art_root = base / "artifacts"
        run_dir.mkdir()
        art_root.mkdir()
        old = (cfg.RUN_DIR, cfg.ART_DIR, rh.RUN_DIR, rh.ART_DIR)
        cfg.RUN_DIR = rh.RUN_DIR = run_dir
        cfg.ART_DIR = rh.ART_DIR = art_root

        seq = {"i": 0}
        plans = [
            {"usable": True, "ptnml": [10, 0, 480, 0, 10]},
            "RAISE",
            {"usable": True, "ptnml": [20, 0, 460, 0, 20]},
        ]

        def fake_run_match(**kwargs):  # noqa: ANN003
            plan = plans[seq["i"]]
            seq["i"] += 1
            if plan == "RAISE":
                raise RuntimeError("A1-rev1 post-run validator FAILED (time_forfeit)")
            return {
                "usable": True,
                "gsprt": {"ptnml": plan["ptnml"], "wins": 0, "losses": 0, "draws": 1000},
                "structural": {"passed": True},
                "book_sha256": "0" * 64,
                "binary_sha256": "0" * 64,
                "param_hash_by_engine": {},
            }

        stubs = {
            "_require_clean_pinned_tree": lambda _sha: {
                "harness_commit_sha": "abc",
                "harness_tree_dirty": False,
                "harness_dirty_paths_sample": [],
                "harness_commit_expected_pin": "abc",
                "harness_commit_matches_pin": True,
            },
            "_load_tuned_validated": lambda _p: {"Param_mu_n": 41},
            "_ensure_nabla": lambda: None,
            "_ensure_shuffles": lambda: None,
            "_param_hash": lambda: "baselinehash",
        }
        saved = {k: getattr(rh, k) for k in stubs}
        for k, v in stubs.items():
            setattr(rh, k, v)
        saved_run = rh.run_match
        saved_md = rh.measure_move_diff_frac
        saved_ph = rh.param_hash_for_options
        saved_req = rh.require_fastchess_183
        saved_lock = rh.load_shuffle_lock
        rh.run_match = fake_run_match
        rh.measure_move_diff_frac = lambda **_k: {
            "move_diff_frac": 0.1,
            "move_diff_n": 1,
            "move_diff_sample_n": 10,
        }
        rh.param_hash_for_options = lambda *_a, **_k: "tunedhash"
        rh.require_fastchess_183 = lambda **_k: {
            "fastchess_version": "1.8.3",
            "fastchess_sha256_ok": True,
        }
        rh.load_shuffle_lock = lambda: {
            "books": {"8moves_v3": {"shuffled_sha256": "0" * 64}}
        }
        import subprocess as sp

        saved_check = sp.check_call
        sp.check_call = lambda *_a, **_k: 0
        ns = argparse.Namespace(
            tuned=pathlib.Path("/tmp/fake_tuned.uci"),
            expected_harness_sha="abc",
            level=1,
        )
        try:
            rh.cmd_measure_sigma_pg(ns)
            assert (run_dir / "sigma_pg_L1.json").is_file()
            try:
                rh.cmd_measure_sigma_pg(ns)
                raise AssertionError("expected exception from forfeit")
            except (RuntimeError, SystemExit) as exc:
                assert "forfeit" in str(exc).lower() or "FAILED" in str(exc) or exc.code == 1
            assert (run_dir / "sigma_pg_L1.INVALID.json").is_file()
            assert not (run_dir / "sigma_pg_L1.json").is_file()
            rh.cmd_measure_sigma_pg(ns)
            cur = prefer_result_json(run_dir, "sigma_pg_L1")
            assert cur is not None and cur.name == "sigma_pg_L1.json"
        finally:
            rh.run_match = saved_run
            os.environ.pop("NABLA_BENCH_PHASE", None)
            rh.measure_move_diff_frac = saved_md
            rh.param_hash_for_options = saved_ph
            rh.require_fastchess_183 = saved_req
            rh.load_shuffle_lock = saved_lock
            sp.check_call = saved_check
            for k, v in saved.items():
                setattr(rh, k, v)
            cfg.RUN_DIR, cfg.ART_DIR, rh.RUN_DIR, rh.ART_DIR = old


def test_ava_prime_exception_invalidates_pass_report() -> None:
    """G-A: run_match exception INVALID/supersedes prior pass:true A′ report."""
    import argparse
    import tempfile

    import run_harness as rh
    import harness.config as cfg
    from harness.a2_allowlist import prefer_result_json

    with tempfile.TemporaryDirectory() as td:
        base = pathlib.Path(td)
        run_dir = base / "runs"
        art_root = base / "artifacts"
        run_dir.mkdir()
        art_root.mkdir()
        old = (cfg.RUN_DIR, cfg.ART_DIR, rh.RUN_DIR, rh.ART_DIR)
        cfg.RUN_DIR = rh.RUN_DIR = run_dir
        cfg.ART_DIR = rh.ART_DIR = art_root

        # Seed a prior pass:true report.
        prior = {
            "family": "outside_confirmatory",
            "pass": True,
            "failures": [],
            "usable": True,
        }
        (run_dir / "validate_ava_prime_L1.json").write_text(
            json.dumps(prior), encoding="utf-8"
        )

        def boom(**_k):  # noqa: ANN003
            raise RuntimeError("injected run_match failure")

        stubs = {
            "_require_clean_pinned_tree": lambda _sha: {
                "harness_commit_sha": "abc",
                "harness_tree_dirty": False,
                "harness_dirty_paths_sample": [],
                "harness_commit_expected_pin": "abc",
                "harness_commit_matches_pin": True,
            },
            "_ensure_nabla": lambda: None,
            "_ensure_shuffles": lambda: None,
            "_param_hash": lambda: "baselinehash",
            "discover_param_catalog": lambda **_k: {
                "Param_mu_n": {"default": 40, "min": 0, "max": 100}
            },
            "require_a2_allowlisted_perturbation": lambda **_k: {
                "knob": "Param_mu_n",
                "delta_milli": 3,
                "sign": 1,
                "candidate_milli": 43,
                "source": "tools/benchmark/precheck/a2_result.json",
            },
            "validate_param_milli": lambda *_a, **_k: None,
            "param_hash_for_options": lambda *_a, **_k: "primehash",
            "measure_move_diff_frac": lambda **_k: {
                "move_diff_frac": 0.05,
                "move_diff_n": 75,
                "move_diff_sample_n": 1500,
            },
            "require_fastchess_183": lambda **_k: {
                "fastchess_version": "1.8.3",
                "fastchess_sha256_ok": True,
            },
            "nabla_engine": lambda *a, **k: type(
                "E", (), {"name": a[0], "options": {}}
            )(),
        }
        saved = {k: getattr(rh, k) for k in stubs}
        for k, v in stubs.items():
            setattr(rh, k, v)
        saved_run = rh.run_match
        rh.run_match = boom
        import subprocess as sp

        saved_check = sp.check_call
        sp.check_call = lambda *_a, **_k: 0
        try:
            try:
                rh.cmd_validate_ava_prime(
                    argparse.Namespace(
                        param="Param_mu_n",
                        perturb_milli=3,
                        min_move_diff_frac=0.02,
                        expected_harness_sha="abc",
                        level=1,
                        rounds=150,
                    )
                )
                raise AssertionError("expected run_match exception")
            except RuntimeError as exc:
                assert "injected" in str(exc)
            inv = run_dir / "validate_ava_prime_L1.INVALID.json"
            assert inv.is_file()
            assert not (run_dir / "validate_ava_prime_L1.json").is_file()
            data = json.loads(inv.read_text(encoding="utf-8"))
            assert data.get("pass") is False
            assert data.get("invalid") is True
            cur = prefer_result_json(run_dir, "validate_ava_prime_L1")
            assert cur is not None and cur.name.endswith(".INVALID.json")
        finally:
            rh.run_match = saved_run
            sp.check_call = saved_check
            for k, v in saved.items():
                setattr(rh, k, v)
            cfg.RUN_DIR, cfg.ART_DIR, rh.RUN_DIR, rh.ART_DIR = old


def test_a32_h5_rounds_anchor_margin_clamps_and_stops() -> None:
    """PL A3.2: L1 anchor σ=0.5025 → corrected 19826, margined 21809; clamps; σ≤0."""
    import math

    from harness.recompute_h5_p90 import corrected_p90_rounds, recommend_rounds

    # Reference point.
    assert approx(corrected_p90_rounds(0.5025), 19826.0, 1e-9)
    ref = recommend_rounds(0.5025, current_rounds=20_000)
    assert ref["corrected_p90_rounds"] == 19826.0
    assert ref["margined_rounds"] == 21_809  # ceil(1.10 * 19826)
    assert ref["recommended_rounds"] == 21_809
    assert ref["must_raise"] is True
    assert ref["stop_and_report_to_pl"] is False
    assert ref["anchor_sigma_pg"] == 0.5025
    assert ref["anchor_p90_rounds_true_plus5"] == 19_826
    assert ref["anchor_p90_games_true_plus5"] == 39_652
    assert ref["anchor_margin"] == 1.10

    # 20k floor (low σ).
    low = recommend_rounds(0.30, current_rounds=20_000)
    assert low["margined_rounds"] < 20_000 or math.ceil(1.10 * corrected_p90_rounds(0.30)) < 20_000
    assert low["recommended_rounds"] == 20_000
    assert low["must_raise"] is False
    assert low["stop_and_report_to_pl"] is False

    # 34.2k cap via margin; σ=0.65 triggers stop.
    hi = recommend_rounds(0.65, current_rounds=20_000)
    assert hi["stop_and_report_to_pl"] is True
    assert hi["stop_reason"] == "sigma_pg>=0.65"
    assert hi["recommended_rounds"] is None
    assert hi["corrected_p90_rounds"] <= 34_200 or hi["stop_and_report_to_pl"]

    # corrected > 34200 also stops (very large σ).
    huge = recommend_rounds(0.80, current_rounds=20_000)
    assert huge["corrected_p90_rounds"] > 34_200
    assert huge["stop_and_report_to_pl"] is True

    # σ ≤ 0 raises.
    try:
        recommend_rounds(0.0)
        raise AssertionError("expected ValueError for σ<=0")
    except ValueError:
        pass
    try:
        corrected_p90_rounds(-1.0)
        raise AssertionError("expected ValueError for σ<=0")
    except ValueError:
        pass

    # Never lower when current is already above margined.
    held = recommend_rounds(0.5025, current_rounds=25_000)
    assert held["recommended_rounds"] == 25_000
    assert held["must_raise"] is False


def test_p10_a32_l0_l2_rounds_table_via_recommend_rounds() -> None:
    """P-10 / A3.2: L0/L2 p90 table via real recommend_rounds (H5 sizing path)."""
    from harness.recompute_h5_p90 import (
        corrected_p90_rounds,
        p90_games_at_sigma,
        recommend_rounds,
    )
    import run_harness as rh

    # Same object the harness embeds as h5_p90_recommendation after σ.
    assert rh.recommend_rounds is recommend_rounds

    # p90_games(σ) = 39652·(σ/0.5025)²; corrected = games/2.
    for sigma in (0.4198, 0.4555, 0.5025, 0.60, 0.6499, 0.65):
        games = 39_652 * (sigma / 0.5025) ** 2
        assert abs(p90_games_at_sigma(sigma) - games) <= 0.1
        assert abs(corrected_p90_rounds(sigma) - games / 2.0) <= 0.1

    cases = [
        # σ, label, corrected_rounds, margined, final (or None = stop)
        (0.4198, "L0", 13_837.2, 15_221, 20_000),
        (0.4555, "L2", 16_290.7, 17_920, 20_000),
        (0.5025, "anchor", 19_826.0, 21_809, 21_809),
        (0.60, None, 28_266.1, 31_093, 31_093),
        (0.6499, None, 33_163.2, 36_480, 34_200),
        (0.65, None, None, None, None),
    ]
    for sigma, _label, corr_exp, marg_exp, final_exp in cases:
        out = recommend_rounds(sigma, current_rounds=20_000)
        if final_exp is None:
            assert out["stop_and_report_to_pl"] is True
            assert out["stop_reason"] == "sigma_pg>=0.65"
            assert out["recommended_rounds"] is None
            continue
        assert abs(out["corrected_p90_rounds"] - corr_exp) <= 0.1
        assert out["margined_rounds"] == marg_exp
        assert out["recommended_rounds"] == final_exp
        assert out["stop_and_report_to_pl"] is False
        # L0/L2 σ values share the H5 sizing entrypoint (no level branch).
        assert out["anchor_sigma_pg"] == 0.5025
        assert out["anchor_p90_games_true_plus5"] == 39_652


def test_v33_32_compress_cull_verify_export_and_no_zst_delete() -> None:
    """V33-32: verify-before-raw-delete; never drop .zst; phase-3+ export."""
    import hashlib
    import importlib
    import sys
    import tempfile
    import types

    from harness.match import GIT_TRACKED_ARTIFACT_MAX_BYTES, compress_cull

    assert GIT_TRACKED_ARTIFACT_MAX_BYTES == 5 * 1024 * 1024

    with tempfile.TemporaryDirectory() as td:
        base = pathlib.Path(td)
        export_ok = base / "export"
        export_ok.mkdir()
        art = base / "art"
        art.mkdir()
        payload = b'[Event "t"]\n\n1. e4 e5 *\n' * 50

        # Good verify: zst survives; raw deleted; sha/size in meta; exported.
        pgn = art / "runA.pgn"
        pgn.write_bytes(payload)
        meta = compress_cull(pgn, "pgn", run_id="runA", phase=3, export_dir=export_ok)
        zst = pathlib.Path(meta["pgn_zst"])
        assert zst.is_file()
        assert not pgn.exists()
        assert meta["raw_deleted"] is True
        assert meta["zst_verified"] is True
        assert meta["zst_bytes"] == zst.stat().st_size
        assert meta["zst_sha256"] == hashlib.sha256(zst.read_bytes()).hexdigest()
        exported = export_ok / "runA.pgn.zst"
        assert exported.is_file()
        assert meta["pgn_export"] == str(exported)
        assert exported.read_bytes() == zst.read_bytes()

        # Corrupt zst (fake zstandard): raw kept; zst never deleted.
        pgn_bad = art / "runD.pgn"
        pgn_bad.write_bytes(payload)
        fake = types.ModuleType("zstandard")

        class _FC:
            def __init__(self, level: int = 3) -> None:
                pass

            def compress(self, data: bytes) -> bytes:
                return b"x" * 16

        class _FD:
            def decompress(self, data: bytes) -> bytes:
                raise RuntimeError("corrupt zst")

        fake.ZstdCompressor = _FC  # type: ignore[attr-defined]
        fake.ZstdDecompressor = _FD  # type: ignore[attr-defined]
        saved_zstd = sys.modules.get("zstandard")
        sys.modules["zstandard"] = fake
        try:
            meta_bad = compress_cull(
                pgn_bad, "pgn", run_id="runD", phase=1, export_dir=export_ok
            )
        finally:
            if saved_zstd is not None:
                sys.modules["zstandard"] = saved_zstd
            else:
                sys.modules.pop("zstandard", None)
                importlib.import_module("zstandard")
        assert pgn_bad.exists()
        assert pathlib.Path(meta_bad["pgn_zst"]).is_file()
        assert meta_bad["raw_deleted"] is False
        assert meta_bad["zst_verified"] is False

        # >5 MiB payload still exported on phase-3; size never culls the zst.
        big = art / "runBig.pgn"
        big.write_bytes(os.urandom(6 * 1024 * 1024))
        meta_big = compress_cull(
            big, "pgn", run_id="runBig", phase=3, export_dir=export_ok
        )
        zst_big = pathlib.Path(meta_big["pgn_zst"])
        assert zst_big.is_file()
        assert "zst_deleted_over_5mb" not in meta_big
        assert (export_ok / "runBig.pgn.zst").is_file()
        assert meta_big["zst_bytes"] == zst_big.stat().st_size
        assert meta_big["zst_sha256"]

        # Registered export outside the store mount is refused.
        pgn_e = art / "runE.pgn"
        pgn_e.write_bytes(payload)
        outside = base / "outside_export"
        outside.mkdir()
        try:
            compress_cull(
                pgn_e,
                "pgn",
                run_id="runE",
                phase=3,
                export_dir=outside,
                require_registered_store=True,
            )
            raise AssertionError("expected RuntimeError for export dir outside store")
        except RuntimeError as exc:
            assert (
                "store" in str(exc).lower()
                or "registered" in str(exc).lower()
                or "under" in str(exc).lower()
            )

        # Refuse overwrite of an existing export with the same run-id.
        pgn_ow = art / "runOW.pgn"
        pgn_ow.write_bytes(payload)
        compress_cull(pgn_ow, "pgn", run_id="runOW", phase=3, export_dir=export_ok)
        pgn_ow2 = art / "runOW2.pgn"
        pgn_ow2.write_bytes(payload)
        try:
            compress_cull(
                pgn_ow2, "pgn", run_id="runOW", phase=3, export_dir=export_ok
            )
            raise AssertionError("expected RuntimeError refusing overwrite")
        except RuntimeError as exc:
            assert "overwrite" in str(exc).lower()

        # N1: refuse existing and dangling symlink destinations.
        pgn_sy = art / "runSY.pgn"
        pgn_sy.write_bytes(payload)
        link_existing = export_ok / "runSY.pgn.zst"
        link_existing.symlink_to(export_ok / "runOW.pgn.zst")
        try:
            compress_cull(
                pgn_sy, "pgn", run_id="runSY", phase=3, export_dir=export_ok
            )
            raise AssertionError("expected RuntimeError refusing existing symlink")
        except RuntimeError as exc:
            assert "symlink" in str(exc).lower() or "overwrite" in str(exc).lower()
        link_existing.unlink()
        # Prior attempt may have deleted the raw after verify; rewrite it.
        pgn_sy.write_bytes(payload)
        dangling = export_ok / "runSY.pgn.zst"
        dangling.symlink_to(export_ok / "no_such_target.pgn.zst")
        assert dangling.is_symlink() and not dangling.exists()
        try:
            compress_cull(
                pgn_sy, "pgn", run_id="runSY", phase=3, export_dir=export_ok
            )
            raise AssertionError("expected RuntimeError refusing dangling symlink")
        except RuntimeError as exc:
            assert "symlink" in str(exc).lower() or "overwrite" in str(exc).lower()
        dangling.unlink(missing_ok=True)


def test_approx_llr_stop_labelling() -> None:
    """M1: no stop line → INVALID; sprt_accept_* only with stop + exact beyond bound.

    Cases through resolve_sprt_verdict (not only the helper):
    (a) no-stop in-band → sprt_continue_before_cap_error
    (b) no-stop, fc past bound, exact 5.789 → INVALID (never accept on approx alone)
    (c) no-stop, fc at lower, exact = lower+0.0055 → not accept_h0
    (d) stop line + exact beyond bound → sprt_accept_h0/h1
    Exact-LLR cap path unchanged.
    """
    from harness.match import (
        SPRT_ACCEPT_H0,
        SPRT_ACCEPT_H1,
        SPRT_APPROX_CONTINUE,
        approx_llr_stopped_reason,
        resolve_sprt_verdict,
    )

    # Evaluator probe bounds.
    lower = -2.989
    upper = 5.024
    max_games = 40_000

    # Helper still maps LLR vs bounds to label *names* only.
    assert approx_llr_stopped_reason(upper + 0.1, lower, upper) == SPRT_ACCEPT_H1
    assert approx_llr_stopped_reason(lower - 0.1, lower, upper) == SPRT_ACCEPT_H0
    assert approx_llr_stopped_reason(0.0, lower, upper) == SPRT_APPROX_CONTINUE

    # (a) no stop line, in-band → INVALID continue-before-cap
    in_band = resolve_sprt_verdict(
        fastchess_verdict=None,
        fastchess_llr=0.1,
        harness_llr=0.1,
        games=100,
        max_games=max_games,
        lower_bound=lower,
        upper_bound=upper,
    )
    assert in_band["decision"] == "invalid_run"
    assert in_band["force_invalid"] is True
    assert in_band["stopped_reason"] == "sprt_continue_before_cap_error"

    # (b) no stop line, fc past upper, exact 5.789 → INVALID (not accept_h1)
    past = resolve_sprt_verdict(
        fastchess_verdict=None,
        fastchess_llr=5.79,
        harness_llr=5.789,
        games=100,
        max_games=max_games,
        lower_bound=lower,
        upper_bound=upper,
    )
    assert past["decision"] == "invalid_run"
    assert past["stopped_reason"] == "sprt_continue_before_cap_error"
    assert past["stopped_reason"] != SPRT_ACCEPT_H1

    # (c) no stop, fc at lower, exact still inside → not accept_h0
    near_lo = resolve_sprt_verdict(
        fastchess_verdict=None,
        fastchess_llr=lower,
        harness_llr=lower + 0.0055,
        games=100,
        max_games=max_games,
        lower_bound=lower,
        upper_bound=upper,
    )
    assert near_lo["decision"] != "accept_h0"
    assert near_lo["stopped_reason"] != SPRT_ACCEPT_H0
    assert near_lo["stopped_reason"] == "sprt_continue_before_cap_error"

    # (d) stop line + exact beyond bound → sprt_accept_* label
    stop_h1 = resolve_sprt_verdict(
        fastchess_verdict="accept_h1",
        fastchess_llr=upper + 0.5,
        harness_llr=upper + 0.5,
        games=100,
        max_games=max_games,
        lower_bound=lower,
        upper_bound=upper,
    )
    assert stop_h1["decision"] == "accept_h1"
    assert stop_h1["stopped_reason"] == SPRT_ACCEPT_H1
    stop_h0 = resolve_sprt_verdict(
        fastchess_verdict="accept_h0",
        fastchess_llr=lower - 0.5,
        harness_llr=lower - 0.5,
        games=100,
        max_games=max_games,
        lower_bound=lower,
        upper_bound=upper,
    )
    assert stop_h0["decision"] == "accept_h0"
    assert stop_h0["stopped_reason"] == SPRT_ACCEPT_H0

    # Exact-LLR path at the cap unchanged.
    exact_hi = resolve_sprt_verdict(
        fastchess_verdict=None,
        fastchess_llr=None,
        harness_llr=upper + 0.01,
        games=1000,
        max_games=1000,
        lower_bound=lower,
        upper_bound=upper,
    )
    assert exact_hi["stopped_reason"] == "cap_exact_llr_accept_h1"


def test_v33_34_distinct_sprt_disagreement_reasons() -> None:
    """V33-34: ΔLLR and stop-vs-exact (check b) emit distinct stopped_reason."""
    from harness.match import (
        SPRT_DELTA_LLR_ERROR,
        SPRT_STOP_VS_EXACT_ERROR,
        resolve_sprt_verdict,
    )
    from harness.registration import SPRT_STOPPED_REASONS, registration_manifest

    assert SPRT_DELTA_LLR_ERROR == "sprt_delta_llr_error"
    assert SPRT_STOP_VS_EXACT_ERROR == "sprt_stop_vs_exact_error"
    assert SPRT_DELTA_LLR_ERROR in SPRT_STOPPED_REASONS
    assert SPRT_STOP_VS_EXACT_ERROR in SPRT_STOPPED_REASONS
    assert "sprt_llr_disagreement_error" not in SPRT_STOPPED_REASONS
    assert "sprt_llr_disagreement_error" not in registration_manifest()["sprt_stopped_reasons"]

    lower = math.log(0.05 / (1.0 - 0.05))
    upper = math.log((1.0 - 0.05) / 0.05)

    delta = resolve_sprt_verdict(
        fastchess_verdict=None,
        fastchess_llr=2.95,
        harness_llr=-116.8,
        games=100,
        max_games=1000,
        lower_bound=lower,
        upper_bound=upper,
    )
    assert delta["stopped_reason"] == SPRT_DELTA_LLR_ERROR

    # Check b: LLRs agree, before cap, H1 stop but exact LLR far below upper.
    check_b = resolve_sprt_verdict(
        fastchess_verdict="accept_h1",
        fastchess_llr=-0.5,
        harness_llr=-0.5,
        games=100,
        max_games=20_000,
        lower_bound=lower,
        upper_bound=upper,
    )
    assert check_b["stopped_reason"] == SPRT_STOP_VS_EXACT_ERROR
    assert check_b["stopped_reason"] != SPRT_DELTA_LLR_ERROR
    assert check_b["decision"] == "invalid_run"
    assert check_b["force_invalid"] is True


def test_h1_forfeit_survives_compress_cull() -> None:
    """H1: post_run_validate before cull; forfeit PGN → INVALID time_forfeit after cull."""
    import tempfile

    from harness.config import EngineConfig
    from harness.match import BENCH_PHASE_ENV, run_match

    td = pathlib.Path(tempfile.mkdtemp())
    book = td / "book.pgn"
    book.write_text(
        '[Event "o1"]\n[Result "*"]\n\n1. e4 e5 *\n\n'
        '[Event "o2"]\n[Result "*"]\n\n1. d4 d5 *\n',
        encoding="utf-8",
    )
    forfeit_pgn = (
        '[Event "h1"]\n[White "Nabla-A"]\n[Black "Nabla-B"]\n'
        '[Result "0-1"]\n[Termination "time forfeit"]\n\n'
        "1. e4 e5 0-1\n\n"
        '[Event "h1"]\n[White "Nabla-B"]\n[Black "Nabla-A"]\n'
        '[Result "1-0"]\n[Termination "normal"]\n\n'
        "1. e4 e5 1-0\n"
    )
    # Also cover >5 MiB: pad with comment text so raw exceeds the git policy size
    # while still carrying the forfeit game (H5-size gap closed).
    pad = "{ " + ("x" * (5 * 1024 * 1024 + 100)) + " }\n"
    big_forfeit = forfeit_pgn.replace("1. e4 e5 0-1\n", f"1. e4 e5 {pad}0-1\n", 1)
    eng_a = EngineConfig(name="Nabla-A", kind="nabla", options={"Level": 1})
    eng_b = EngineConfig(name="Nabla-B", kind="nabla", options={"Level": 1})
    old_phase = os.environ.pop(BENCH_PHASE_ENV, None)
    try:
        try:
            run_match(
                tag="h1_forfeit_cull",
                eng_a=eng_a,
                eng_b=eng_b,
                level=1,
                book=book,
                seed=1,
                rounds=1,
                elo0=-1000,
                elo1=1000,
                alpha=0.05,
                beta=0.05,
                elo_model="normalized",
                label="h1_forfeit",
                opening_order="sequential",
                confirmatory=False,
                expected_param_hash="aaaaaaaaaaaaaaaa",
                do_replay=False,
                abort_on_structural_fail=False,
                write_summary_json=False,
                inject={
                    "stdout": _mock_fastchess_stdout(),
                    "pgn": big_forfeit,
                    "log": "\n".join(
                        [
                            "0 Nabla-A <--- position startpos",
                            "0 Nabla-A <--- go nodes 1000000000",
                            _tel_line("Nabla-A", 1, "aaaaaaaaaaaaaaaa"),
                            "0 Nabla-A ---> bestmove e2e4",
                            "0 Nabla-B <--- position startpos moves e2e4",
                            "0 Nabla-B <--- go nodes 1000000000",
                            _tel_line("Nabla-B", 1, "bbbbbbbbbbbbbbbb"),
                            "0 Nabla-B ---> bestmove e7e5",
                        ]
                    ),
                },
            )
            raise AssertionError("expected RuntimeError on time_forfeit after cull")
        except RuntimeError as exc:
            assert "time_forfeit" in str(exc)
    finally:
        if old_phase is None:
            os.environ.pop(BENCH_PHASE_ENV, None)
        else:
            os.environ[BENCH_PHASE_ENV] = old_phase


def test_h1_pgn_missing_fail_closed() -> None:
    """H1: missing PGN on non-inject → post ok=False reason pgn_missing."""
    from harness.match import post_run_validate

    post = post_run_validate(
        pgn_path=pathlib.Path("/nonexistent-h1-missing.pgn"),
        engine_log="",
        move_rows=[],
        expected_level=1,
        opening_start_1based=1,
        require_pgn=True,
    )
    assert post["ok"] is False
    assert post["invalid_reason"] == "pgn_missing"


def test_f1_require_min_pairs_writes_sigma_invalid() -> None:
    """F1: usable σ with 102 pairs → INVALID written; old usable no longer current."""
    import argparse
    import tempfile

    import run_harness as rh
    import harness.config as cfg

    with tempfile.TemporaryDirectory() as td:
        base = pathlib.Path(td)
        run_dir = base / "runs"
        art_root = base / "artifacts"
        run_dir.mkdir()
        art_root.mkdir()
        old = (cfg.RUN_DIR, cfg.ART_DIR, rh.RUN_DIR, rh.ART_DIR)
        cfg.RUN_DIR = rh.RUN_DIR = run_dir
        cfg.ART_DIR = rh.ART_DIR = art_root

        # Seed an old usable σ that must be superseded.
        (run_dir / "sigma_pg_L1.json").write_text(
            json.dumps({"usable": True, "sigma_pg": 0.4}), encoding="utf-8"
        )
        (art_root / "sigma_pg_L1").mkdir(parents=True)
        (art_root / "sigma_pg_L1" / "sigma_pg_L1.json").write_text(
            json.dumps({"usable": True, "sigma_pg": 0.4}), encoding="utf-8"
        )

        def fake_run_match(**kwargs):  # noqa: ANN003
            return {
                "usable": True,
                "gsprt": {
                    "ptnml": [2, 0, 98, 0, 2],  # 102 pairs
                    "wins": 0,
                    "losses": 0,
                    "draws": 204,
                },
                "structural": {"passed": True},
                "book_sha256": "0" * 64,
                "binary_sha256": "0" * 64,
                "param_hash_by_engine": {},
                "pgn": {},
            }

        stubs = {
            "_require_clean_pinned_tree": lambda _sha: {
                "harness_commit_sha": "abc",
                "harness_tree_dirty": False,
                "harness_dirty_paths_sample": [],
                "harness_commit_expected_pin": "abc",
                "harness_commit_matches_pin": True,
            },
            "_load_tuned_validated": lambda _p: {"Param_mu_n": 41},
            "_ensure_nabla": lambda: None,
            "_ensure_shuffles": lambda: None,
            "_param_hash": lambda: "baselinehash",
        }
        saved = {k: getattr(rh, k) for k in stubs}
        for k, v in stubs.items():
            setattr(rh, k, v)
        saved_run = rh.run_match
        saved_md = rh.measure_move_diff_frac
        saved_ph = rh.param_hash_for_options
        saved_req = rh.require_fastchess_183
        saved_lock = rh.load_shuffle_lock
        saved_ensure = rh.ensure_pgn_export_ready
        saved_force = rh.force_bench_phase_export
        rh.run_match = fake_run_match
        rh.measure_move_diff_frac = lambda **_k: {
            "move_diff_frac": 0.1,
            "move_diff_n": 1,
            "move_diff_sample_n": 10,
        }
        rh.param_hash_for_options = lambda *_a, **_k: "tunedhash"
        rh.require_fastchess_183 = lambda **_k: {
            "fastchess_version": "1.8.3",
            "fastchess_sha256_ok": True,
        }
        rh.load_shuffle_lock = lambda: {
            "books": {"8moves_v3": {"shuffled_sha256": "0" * 64}}
        }
        rh.ensure_pgn_export_ready = lambda **_k: pathlib.Path(td)
        rh.force_bench_phase_export = lambda *_a, **_k: None
        import subprocess as sp

        saved_check = sp.check_call
        sp.check_call = lambda *_a, **_k: 0
        try:
            try:
                rh.cmd_measure_sigma_pg(
                    argparse.Namespace(
                        tuned=pathlib.Path("/tmp/fake_tuned.uci"),
                        expected_harness_sha="abc",
                        level=1,
                    )
                )
                raise AssertionError("expected SystemExit on <500 pairs")
            except SystemExit:
                pass
            assert (run_dir / "sigma_pg_L1.INVALID.json").is_file()
            assert not (run_dir / "sigma_pg_L1.json").is_file()
            inv = json.loads(
                (run_dir / "sigma_pg_L1.INVALID.json").read_text(encoding="utf-8")
            )
            assert inv.get("invalid") is True
            assert "pair" in str(inv.get("invalid_reason", "")).lower()
            assert list(run_dir.glob("sigma_pg_L1.superseded-*.json"))
        finally:
            os.environ.pop("NABLA_BENCH_PHASE", None)
            rh.run_match = saved_run
            rh.measure_move_diff_frac = saved_md
            rh.param_hash_for_options = saved_ph
            rh.require_fastchess_183 = saved_req
            rh.load_shuffle_lock = saved_lock
            rh.ensure_pgn_export_ready = saved_ensure
            rh.force_bench_phase_export = saved_force
            sp.check_call = saved_check
            for k, v in saved.items():
                setattr(rh, k, v)
            cfg.RUN_DIR, cfg.ART_DIR, rh.RUN_DIR, rh.ART_DIR = old


def test_f2_sigma_exemption_restricted_and_h5_label_refused() -> None:
    """F2: exemption only for non-finite LLR + elo±1000 + !confirmatory; refuse in H5."""
    import tempfile

    from harness.config import EngineConfig
    from harness.match import run_match

    td = pathlib.Path(tempfile.mkdtemp())
    book = td / "book.pgn"
    book.write_text('[Event "o"]\n[Result "*"]\n\n1. e4 *\n', encoding="utf-8")
    ph_a, ph_b = "aaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbb"
    log = "\n".join(
        [
            "0 Nabla-A <--- position startpos",
            "0 Nabla-A <--- go nodes 1000000000",
            _tel_line("Nabla-A", 1, ph_a),
            "0 Nabla-A ---> bestmove e2e4",
            "0 Nabla-B <--- position startpos moves e2e4",
            "0 Nabla-B <--- go nodes 1000000000",
            _tel_line("Nabla-B", 1, ph_b),
            "0 Nabla-B ---> bestmove e7e5",
        ]
    )
    eng_a = EngineConfig(name="Nabla-A", kind="nabla", options={"Level": 1})
    eng_b = EngineConfig(name="Nabla-B", kind="nabla", options={"Level": 1})

    # Bare label=sigma_pg with finite LLR / non-±1000 elo is NOT exempt.
    stdout_finite = (
        "Games: 2, Wins: 1, Losses: 1, Draws: 0, Points: 1.0 (50.00 %)\n"
        "Ptnml(0-2): [0, 1, 0, 1, 0], WL/DD Ratio: 1.00\n"
        "LLR: 0.10 (3.4%) (-2.94, 2.94) [0.00, 5.00]\n"
        "Finished match\n"
    )
    r = run_match(
        tag="f2_no_exempt",
        eng_a=eng_a,
        eng_b=eng_b,
        level=1,
        book=book,
        seed=1,
        rounds=1,
        elo0=0.0,
        elo1=5.0,
        alpha=0.05,
        beta=0.05,
        elo_model="normalized",
        label="sigma_pg",
        opening_order="sequential",
        confirmatory=False,
        expected_param_hash=ph_a,
        expected_hashes_by_engine={"Nabla-A": ph_a, "Nabla-B": ph_b},
        do_replay=False,
        abort_on_structural_fail=False,
        write_summary_json=False,
        inject={"stdout": stdout_finite, "pgn": "", "log": log},
    )
    assert r["gsprt"].get("sprt_gate_exempt") in (False, None)
    assert r["gsprt"]["stopped_reason"] != "sigma_measurement_exempt_from_sprt_gate"

    # sigma_pg label inside confirmatory/H5 is refused.
    try:
        run_match(
            tag="f2_h5_refuse",
            eng_a=eng_a,
            eng_b=eng_b,
            level=1,
            book=book,
            seed=1,
            rounds=1,
            elo0=-1000,
            elo1=1000,
            alpha=0.05,
            beta=0.05,
            elo_model="normalized",
            label="sigma_pg",
            opening_order="sequential",
            confirmatory=True,
            expected_param_hash=ph_a,
            expected_hashes_by_engine={"Nabla-A": ph_a, "Nabla-B": ph_b},
            do_replay=False,
            abort_on_structural_fail=False,
            write_summary_json=False,
            inject={
                "stdout": (
                    "Games: 2, Wins: 1, Losses: 1, Draws: 0\n"
                    "Ptnml(0-2): [0, 1, 0, 1, 0]\n"
                    "LLR: -nan (nan%) (-2.94, 2.94) [-1000.00, 1000.00]\n"
                    "Finished match\n"
                ),
                "pgn": "",
                "log": log,
            },
        )
        raise AssertionError("expected refuse sigma_pg inside H5/confirmatory")
    except RuntimeError as exc:
        assert "sigma_pg" in str(exc).lower() and "refus" in str(exc).lower()


def test_m3_cmd_run_h5_preflight_and_export_exception_invalid(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """M3: preflight fails before run_match; post-match export exception → INVALID."""
    import argparse

    import harness.match as match_mod
    import run_harness as rh
    from harness.match import BENCH_PHASE_ENV

    run_match_calls: list[dict] = []

    def tracking_run_match(**kwargs):  # noqa: ANN003
        run_match_calls.append(dict(kwargs))
        raise AssertionError("run_match must not be called after preflight fail")

    monkeypatch.setattr(rh, "run_match", tracking_run_match)
    monkeypatch.setattr(
        rh,
        "_require_clean_pinned_tree",
        lambda _sha: {
            "harness_commit_sha": "abc",
            "harness_tree_dirty": False,
            "harness_dirty_paths_sample": [],
            "harness_commit_expected_pin": "abc",
            "harness_commit_matches_pin": True,
        },
    )
    monkeypatch.setattr(
        rh,
        "require_fastchess_183",
        lambda **_k: {"fastchess_version": "1.8.3", "fastchess_sha256_ok": True},
    )
    monkeypatch.setattr(rh, "_load_tuned_validated", lambda _p: {"Param_mu_n": 41})
    monkeypatch.setattr(
        rh,
        "require_h5_ready",
        lambda: {
            "param_hash": "tunedhashdeadbeef",
            "game_screened_builds_k": 1,
            "commit": "abc",
            "tuned_uci_path": "/tmp/fake_tuned.uci",
            "selection_rule": "test",
            "selection_rule_declared_before_first_fit": True,
            "f1_or_tsat_trip_blocks_h5": False,
        },
    )
    monkeypatch.setattr(rh, "param_hash_for_options", lambda *_a, **_k: "tunedhashdeadbeef")
    monkeypatch.setattr(rh, "_param_hash", lambda: "baselinehash")
    monkeypatch.setattr(rh, "_ensure_shuffles", lambda: None)
    monkeypatch.delenv(BENCH_PHASE_ENV, raising=False)

    # (a) nonexistent store mount → preflight fail; run_match never called;
    # M1: no INVALID written (must not mutate prior outcomes).
    missing_mount = tmp_path / "missing_store_mount"
    monkeypatch.setattr(match_mod, "_STORE_ROOT_OVERRIDE", None)
    monkeypatch.setattr(
        match_mod, "DEFAULT_PGN_EXPORT_DIR", missing_mount / "nabla" / "pgn"
    )
    ns = argparse.Namespace(
        tuned=pathlib.Path("/tmp/fake_tuned.uci"),
        expected_harness_sha="abc",
        rounds=None,
    )
    try:
        rh.cmd_run_h5(ns)
        raise AssertionError("expected SystemExit on missing store mount")
    except SystemExit as exc:
        assert exc.code == 1
    assert run_match_calls == [], "preflight must run before run_match"
    inv = rh.RUN_DIR / "h5_confirmatory.INVALID.json"
    assert not inv.is_file(), "preflight must not write INVALID"

    # (b) good mount; run_match raises → INVALID with exception type/message.
    good_mount = tmp_path / "good_store_mount"
    good_mount.mkdir()
    monkeypatch.setattr(match_mod, "_STORE_ROOT_OVERRIDE", good_mount)
    monkeypatch.setattr(
        match_mod, "DEFAULT_PGN_EXPORT_DIR", good_mount / "nabla" / "pgn"
    )
    run_match_calls.clear()

    def raising_run_match(**kwargs):  # noqa: ANN003
        run_match_calls.append(dict(kwargs))
        raise RuntimeError("simulated pgn export failure after match")

    monkeypatch.setattr(rh, "run_match", raising_run_match)
    try:
        rh.cmd_run_h5(ns)
        raise AssertionError("expected SystemExit after export exception")
    except SystemExit as exc:
        assert exc.code == 1
    assert len(run_match_calls) == 1
    inv2 = json.loads(inv.read_text(encoding="utf-8"))
    assert inv2.get("invalid") is True
    blob = json.dumps(inv2)
    assert "RuntimeError" in blob
    assert "simulated pgn export" in blob


def test_m2_registered_export_dir_and_forced_phase3(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """M2: refuse non-store export; missing --bench-phase still forces phase 3."""
    import argparse

    import harness.match as match_mod
    import run_harness as rh
    from harness.match import (
        BENCH_PHASE_ENV,
        PGN_EXPORT_DIR_ENV,
        compress_cull,
        ensure_pgn_export_ready,
        resolve_bench_phase,
    )

    outside = tmp_path / "outside_export"
    outside.mkdir()
    monkeypatch.setenv(PGN_EXPORT_DIR_ENV, str(outside))
    monkeypatch.delenv(BENCH_PHASE_ENV, raising=False)

    # Registered preflight ignores NABLA_PGN_EXPORT_DIR and uses the constant.
    got = ensure_pgn_export_ready(registered=True)
    assert got == match_mod.DEFAULT_PGN_EXPORT_DIR.absolute()
    assert "outside_export" not in str(got)

    # Explicit outside dir with require_registered_store is refused.
    probe_bad = tmp_path / "bad.pgn"
    probe_bad.write_text('[Event "m2"]\n\n1. e4 e5 *\n', encoding="utf-8")
    try:
        compress_cull(
            probe_bad,
            "pgn",
            run_id="m2_outside",
            phase=3,
            export_dir=outside,
            require_registered_store=True,
        )
        raise AssertionError("expected refuse outside registered export")
    except RuntimeError as exc:
        assert "store" in str(exc).lower() or "registered" in str(exc).lower()

    monkeypatch.delenv(PGN_EXPORT_DIR_ENV, raising=False)
    monkeypatch.delenv(BENCH_PHASE_ENV, raising=False)
    run_match_calls: list[int] = []
    exported: dict[str, str] = {}

    def phase_forcing_run_match(**kwargs):  # noqa: ANN003
        run_match_calls.append(1)
        assert resolve_bench_phase() == 3
        assert kwargs.get("registered") is True
        probe = rh.ART_DIR / "m2_phase_probe.pgn"
        probe.write_text('[Event "m2"]\n\n1. e4 e5 *\n', encoding="utf-8")
        meta = compress_cull(
            probe,
            "pgn",
            run_id=f"m2_phase_probe_{os.getpid()}",
            phase=None,
            export_dir=None,
            require_registered_store=True,
        )
        exported["path"] = str(meta.get("pgn_export") or "")
        exported["phase"] = str(resolve_bench_phase())
        if meta.get("pgn_export"):
            pathlib.Path(meta["pgn_export"]).unlink(missing_ok=True)
        return {
            "usable": True,
            "gsprt": {
                "ptnml": [10, 0, 480, 0, 10],
                "wins": 0,
                "losses": 0,
                "draws": 1000,
                "decision": "sigma_measurement",
            },
            "structural": {"passed": True},
            "book_sha256": "0" * 64,
            "binary_sha256": "0" * 64,
            "param_hash_by_engine": {},
            "pgn": meta,
        }

    monkeypatch.setattr(rh, "run_match", phase_forcing_run_match)
    monkeypatch.setattr(
        rh,
        "_require_clean_pinned_tree",
        lambda _sha: {
            "harness_commit_sha": "abc",
            "harness_tree_dirty": False,
            "harness_dirty_paths_sample": [],
            "harness_commit_expected_pin": "abc",
            "harness_commit_matches_pin": True,
        },
    )
    monkeypatch.setattr(
        rh,
        "require_fastchess_183",
        lambda **_k: {"fastchess_version": "1.8.3", "fastchess_sha256_ok": True},
    )
    monkeypatch.setattr(rh, "_load_tuned_validated", lambda _p: {"Param_mu_n": 41})
    monkeypatch.setattr(rh, "_ensure_shuffles", lambda: None)
    monkeypatch.setattr(rh, "_param_hash", lambda: "baselinehash")
    monkeypatch.setattr(rh, "param_hash_for_options", lambda *_a, **_k: "tunedhash")
    monkeypatch.setattr(
        rh,
        "measure_move_diff_frac",
        lambda **_k: {"move_diff_frac": 0.1, "move_diff_n": 1, "move_diff_sample_n": 10},
    )
    monkeypatch.setattr(
        rh,
        "load_shuffle_lock",
        lambda: {"books": {"8moves_v3": {"shuffled_sha256": "0" * 64}}},
    )
    import subprocess as sp

    monkeypatch.setattr(sp, "check_call", lambda *_a, **_k: 0)
    run_match_calls.clear()
    rh.cmd_measure_sigma_pg(
        argparse.Namespace(
            tuned=pathlib.Path("/tmp/fake_tuned.uci"),
            expected_harness_sha="abc",
            level=1,
        )
    )
    assert run_match_calls == [1]
    assert exported.get("phase") == "3"
    assert exported.get("path")
    assert "store-ea8ab544" not in exported["path"]


def test_zst_verify_failed_keeps_raw_and_invalidates_run(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """L5: failed zst verify keeps raw, skips export, INVALID zst_verify_failed."""
    import importlib
    import sys
    import types

    from harness.config import EngineConfig
    from harness.match import BENCH_PHASE_ENV, run_match

    book = tmp_path / "book.pgn"
    book.write_text('[Event "o"]\n[Result "*"]\n\n1. e4 *\n', encoding="utf-8")
    ph_a, ph_b = "aaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbb"
    log = "\n".join(
        [
            "0 Nabla-A <--- position startpos",
            "0 Nabla-A <--- go nodes 1000000000",
            _tel_line("Nabla-A", 1, ph_a),
            "0 Nabla-A ---> bestmove e2e4",
            "0 Nabla-B <--- position startpos moves e2e4",
            "0 Nabla-B <--- go nodes 1000000000",
            _tel_line("Nabla-B", 1, ph_b),
            "0 Nabla-B ---> bestmove e7e5",
        ]
    )
    pgn = (
        '[Event "zst"]\n[White "Nabla-A"]\n[Black "Nabla-B"]\n'
        '[Result "1/2-1/2"]\n\n1. e4 e5 1/2-1/2\n\n'
        '[Event "zst2"]\n[White "Nabla-B"]\n[Black "Nabla-A"]\n'
        '[Result "1/2-1/2"]\n\n1. e4 e5 1/2-1/2\n'
    )
    stdout = (
        "Games: 2, Wins: 1, Losses: 1, Draws: 0, Points: 1.0 (50.00 %)\n"
        "Ptnml(0-2): [0, 1, 0, 1, 0], WL/DD Ratio: 1.00\n"
        "LLR: 0.00 (0.0%) (-2.94, 2.94) [-1000.00, 1000.00]\n"
        "Finished match\n"
    )
    eng_a = EngineConfig(name="Nabla-A", kind="nabla", options={"Level": 1})
    eng_b = EngineConfig(name="Nabla-B", kind="nabla", options={"Level": 1})

    fake = types.ModuleType("zstandard")

    class _FC:
        def __init__(self, level: int = 3) -> None:
            pass

        def compress(self, data: bytes) -> bytes:
            return b"not-a-real-zst"

    class _FD:
        def decompress(self, data: bytes) -> bytes:
            raise RuntimeError("corrupt zst")

    fake.ZstdCompressor = _FC  # type: ignore[attr-defined]
    fake.ZstdDecompressor = _FD  # type: ignore[attr-defined]
    saved_zstd = sys.modules.get("zstandard")
    sys.modules["zstandard"] = fake
    monkeypatch.setenv(BENCH_PHASE_ENV, "3")
    try:
        r = run_match(
            tag="zst_verify_fail",
            eng_a=eng_a,
            eng_b=eng_b,
            level=1,
            book=book,
            seed=1,
            rounds=1,
            elo0=-1000,
            elo1=1000,
            alpha=0.05,
            beta=0.05,
            elo_model="normalized",
            label="zst_probe",
            opening_order="sequential",
            confirmatory=False,
            expected_param_hash=ph_a,
            expected_hashes_by_engine={"Nabla-A": ph_a, "Nabla-B": ph_b},
            do_replay=False,
            abort_on_structural_fail=False,
            write_summary_json=False,
            registered=False,
            inject={"stdout": stdout, "pgn": pgn, "log": log},
        )
        assert r["usable"] is False
        assert r["gsprt"]["stopped_reason"] == "zst_verify_failed"
        assert r["pgn"].get("zst_verified") is False
        assert r["pgn"].get("raw_deleted") is False
        assert r["pgn"].get("pgn_export") is None
        assert r["pgn"].get("pgn_export_skipped") == "zst_verify_failed"
        assert pathlib.Path(r["pgn"]["pgn"]).is_file()
    finally:
        if saved_zstd is not None:
            sys.modules["zstandard"] = saved_zstd
        else:
            sys.modules.pop("zstandard", None)
            importlib.import_module("zstandard")


def _unshare_available() -> bool:
    import shutil
    import subprocess

    if shutil.which("unshare") is None:
        return False
    probe = subprocess.run(
        ["unshare", "-Urm", "true"],
        capture_output=True,
        text=True,
        check=False,
    )
    return probe.returncode == 0


def _run_sigma_cli_with_hidden_store(
    *,
    tuned: pathlib.Path,
    expected_sha: str,
    env: dict[str, str],
) -> object:
    """Run measure-sigma-pg with /cursor/stores hidden so the real mount is absent."""
    import shlex
    import subprocess

    pathlib.Path("/tmp/nabla_fake_stores_empty").mkdir(parents=True, exist_ok=True)
    inner = " ".join(
        [
            "mount --rbind /tmp/nabla_fake_stores_empty /cursor/stores",
            "&&",
            shlex.quote(sys.executable),
            shlex.quote(str(ROOT / "tools" / "benchmark" / "run_harness.py")),
            "measure-sigma-pg",
            "--tuned",
            shlex.quote(str(tuned)),
            "--expected-harness-sha",
            shlex.quote(expected_sha),
            "--level",
            "1",
        ]
    )
    return subprocess.run(
        ["unshare", "-Urm", "bash", "-c", inner],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_env_store_override_ignored_by_real_cli(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """M-a: σ CLI ignores NABLA_PGN_STORE_ROOT_TEST; reaches store preflight.

    Optional: needs ``unshare -Urm`` to hide the FUSE mount. Without it, skips
    cleanly — the in-process preflight tests below always run.
    """
    import subprocess

    if not _unshare_available():
        pytest.skip("unshare -Urm unavailable; in-process preflight covers M3")
    fc = ROOT / "tools" / "bench-bin" / "fastchess"
    if not fc.is_file():
        pytest.skip("pinned fastchess absent; in-process preflight covers M3")

    # Valid tuned file (UCI option line). Loaded only after preflight.
    tuned = tmp_path / "tuned.uci"
    tuned.write_text("setoption name Param_chi value 351\n", encoding="utf-8")
    fake_mount = tmp_path / "env_override_mount"
    fake_mount.mkdir()
    before = set(fake_mount.rglob("*"))
    head = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=str(ROOT), text=True
    ).strip()
    env = os.environ.copy()
    env["NABLA_HARNESS_TEST_INJECT"] = "1"
    env["NABLA_PGN_STORE_ROOT_TEST"] = str(fake_mount)
    # Clear test-mode so the subprocess acts like production CLI.
    env.pop("NABLA_HARNESS_TEST_MODE", None)
    proc = _run_sigma_cli_with_hidden_store(
        tuned=tuned, expected_sha=head, env=env
    )
    assert proc.returncode != 0
    combined = (proc.stdout or "") + (proc.stderr or "")
    assert "registered store mount missing" in combined.lower()
    assert '"usable": true' not in combined
    after = set(fake_mount.rglob("*"))
    assert after == before, f"env override mount gained files: {after - before}"
    assert not any(fake_mount.rglob("*.pgn.zst"))


def test_preflight_mkdir_pgn_under_mount_and_missing_mount(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """PL B: missing nabla/pgn is mkdir'd + write-probed; missing store mount fails."""
    import harness.match as match_mod
    from harness.match import _norm_path, ensure_pgn_export_ready

    # Missing mount → failure (via DEFAULT constant, override cleared).
    missing = tmp_path / "no_mount"
    monkeypatch.setattr(match_mod, "_STORE_ROOT_OVERRIDE", None)
    monkeypatch.setattr(match_mod, "DEFAULT_PGN_EXPORT_DIR", missing / "nabla" / "pgn")
    try:
        ensure_pgn_export_ready(registered=True)
        raise AssertionError("expected missing mount to fail")
    except RuntimeError as exc:
        assert "mount" in str(exc).lower() or "writable" in str(exc).lower()

    # Mount exists, pgn/ absent → mkdir -p + write probe succeeds.
    mount = tmp_path / "ok_mount"
    mount.mkdir()
    standin = mount / "nabla" / "pgn"
    monkeypatch.setattr(match_mod, "_STORE_ROOT_OVERRIDE", mount)
    monkeypatch.setattr(match_mod, "DEFAULT_PGN_EXPORT_DIR", standin)
    assert not standin.exists()
    got = ensure_pgn_export_ready(registered=True)
    assert got.is_dir()
    assert got == _norm_path(standin)
    assert os.access(got, os.W_OK)
    # Probe must not leave residue.
    assert not any(got.glob(".nabla_write_probe_*"))


def test_preflight_write_probe_failure_refuses(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """Write-probe failure refuses the run (tmp stand-in only)."""
    import harness.match as match_mod
    from harness.match import ensure_pgn_export_ready

    mount = tmp_path / "probe_fail_mount"
    mount.mkdir()
    standin = mount / "nabla" / "pgn"
    monkeypatch.setattr(match_mod, "_STORE_ROOT_OVERRIDE", mount)
    monkeypatch.setattr(match_mod, "DEFAULT_PGN_EXPORT_DIR", standin)

    def boom(_dest):  # noqa: ANN001
        raise RuntimeError("pgn export dir write probe mismatch: simulated")

    monkeypatch.setattr(match_mod, "probe_export_dir_writable", boom)
    try:
        ensure_pgn_export_ready(registered=True)
        raise AssertionError("expected write probe refuse")
    except RuntimeError as exc:
        assert "write probe" in str(exc).lower()


def test_lexical_test_mode_refuses_real_store_prefix(monkeypatch) -> None:
    """PL §3: test-mode helper refuses the hard-coded prefix with no FS I/O."""
    import harness.match as match_mod
    from harness.match import (
        lexical_under_registered_store,
        refuse_real_store_path_in_test,
    )

    real = "/cursor/stores/store-ea8ab544-e41a-45a9-b269-002a0b3632b2/nabla/pgn"
    assert lexical_under_registered_store(real) is True
    assert lexical_under_registered_store("/tmp/other") is False
    monkeypatch.setenv(match_mod.HARNESS_TEST_MODE_ENV, "1")
    try:
        refuse_real_store_path_in_test(real, via="unit")
        raise AssertionError("expected refuse")
    except RuntimeError as exc:
        assert "test mode refuses" in str(exc).lower()
    # Production mode (flag off) does not raise on the string alone.
    monkeypatch.setenv(match_mod.HARNESS_TEST_MODE_ENV, "0")
    refuse_real_store_path_in_test(real, via="unit_off")

    monkeypatch.setenv(match_mod.HARNESS_TEST_MODE_ENV, "1")
    monkeypatch.setattr(match_mod, "_STORE_ROOT_OVERRIDE", None)
    monkeypatch.setattr(match_mod, "DEFAULT_PGN_EXPORT_DIR", pathlib.Path(real))
    try:
        match_mod.ensure_pgn_export_ready(registered=True)
        raise AssertionError("expected test-mode refuse on real DEFAULT")
    except RuntimeError as exc:
        assert "test mode refuses" in str(exc).lower()
    assert str(match_mod.DEFAULT_PGN_EXPORT_DIR) == real


def test_preflight_does_not_mutate_prior_usable(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """M1: preflight failure must not supersede a prior usable σ/H5 result."""
    import argparse

    import harness.match as match_mod
    import run_harness as rh

    prior = {
        "usable": True,
        "stand_in": False,
        "sigma_pg": 0.5,
        "marker": "prior-usable",
    }
    usable_path = rh.RUN_DIR / "sigma_pg_L1.json"
    usable_path.write_text(json.dumps(prior, indent=2) + "\n", encoding="utf-8")
    (rh.ART_DIR / "sigma_pg_L1").mkdir(parents=True, exist_ok=True)
    (rh.ART_DIR / "sigma_pg_L1" / "sigma_pg_L1.json").write_text(
        usable_path.read_text(encoding="utf-8"), encoding="utf-8"
    )

    missing = tmp_path / "no_mount_for_preflight"
    monkeypatch.setattr(match_mod, "_STORE_ROOT_OVERRIDE", None)
    monkeypatch.setattr(
        match_mod, "DEFAULT_PGN_EXPORT_DIR", missing / "nabla" / "pgn"
    )
    monkeypatch.setattr(
        rh,
        "_require_clean_pinned_tree",
        lambda _sha: {
            "harness_commit_sha": "abc",
            "harness_tree_dirty": False,
            "harness_dirty_paths_sample": [],
            "harness_commit_expected_pin": "abc",
            "harness_commit_matches_pin": True,
        },
    )
    monkeypatch.setattr(
        rh,
        "require_fastchess_183",
        lambda **_k: {"fastchess_version": "1.8.3", "fastchess_sha256_ok": True},
    )
    try:
        rh.cmd_measure_sigma_pg(
            argparse.Namespace(
                tuned=pathlib.Path("/tmp/fake_tuned.uci"),
                expected_harness_sha="abc",
                level=1,
            )
        )
        raise AssertionError("expected SystemExit on preflight")
    except SystemExit as exc:
        assert exc.code == 1
    assert usable_path.is_file()
    kept = json.loads(usable_path.read_text(encoding="utf-8"))
    assert kept.get("marker") == "prior-usable"
    assert kept.get("usable") is True
    assert not (rh.RUN_DIR / "sigma_pg_L1.INVALID.json").is_file()
    assert not list(rh.RUN_DIR.glob("sigma_pg_L1.superseded-*.json"))


def test_l3_pgn_game_count_mismatch() -> None:
    """L3: empty/truncated PGN vs gsprt.games → pgn_game_count_mismatch."""
    import tempfile

    from harness.match import post_run_validate

    td = pathlib.Path(tempfile.mkdtemp())
    empty = td / "empty.pgn"
    empty.write_text("", encoding="utf-8")
    post = post_run_validate(
        pgn_path=empty,
        engine_log="",
        move_rows=[],
        expected_level=1,
        opening_start_1based=1,
        require_pgn=True,
        expected_games=2,
    )
    assert post["ok"] is False
    assert post["invalid_reason"] == "pgn_game_count_mismatch"
    assert post["pgn_game_count"] == 0
    assert post["expected_games"] == 2

    one = td / "one.pgn"
    one.write_text('[Event "a"]\n[Result "1-0"]\n\n1. e4 1-0\n', encoding="utf-8")
    post2 = post_run_validate(
        pgn_path=one,
        engine_log="",
        move_rows=[],
        expected_level=1,
        opening_start_1based=1,
        require_pgn=True,
        expected_games=2,
    )
    assert post2["ok"] is False
    assert post2["invalid_reason"] == "pgn_game_count_mismatch"
    assert post2["pgn_game_count"] == 1


def test_l4_registered_requires_pgn_export(tmp_path: pathlib.Path, monkeypatch) -> None:
    """L4: registered=True without an export → INVALID pgn_export_missing."""
    from harness.config import EngineConfig
    from harness.match import BENCH_PHASE_ENV, run_match

    book = tmp_path / "book.pgn"
    book.write_text('[Event "o"]\n[Result "*"]\n\n1. e4 *\n', encoding="utf-8")
    ph_a, ph_b = "aaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbb"
    # Two games in PGN to match stdout (non-inject count check).
    pgn = (
        '[Event "a"]\n[White "Nabla-A"]\n[Black "Nabla-B"]\n[Result "1-0"]\n\n'
        "1. e4 e5 1-0\n\n"
        '[Event "b"]\n[White "Nabla-B"]\n[Black "Nabla-A"]\n[Result "0-1"]\n\n'
        "1. e4 e5 0-1\n"
    )
    log = "\n".join(
        [
            "0 Nabla-A <--- position startpos",
            "0 Nabla-A <--- go nodes 1000000000",
            _tel_line("Nabla-A", 1, ph_a),
            "0 Nabla-A ---> bestmove e2e4",
            "0 Nabla-B <--- position startpos moves e2e4",
            "0 Nabla-B <--- go nodes 1000000000",
            _tel_line("Nabla-B", 1, ph_b),
            "0 Nabla-B ---> bestmove e7e5",
        ]
    )
    stdout = (
        "Games: 2, Wins: 1, Losses: 1, Draws: 0\n"
        "Ptnml(0-2): [0, 1, 0, 1, 0]\n"
        "LLR: 0.00 (0.0%) (-2.94, 2.94) [0.00, 5.00]\n"
        "Finished match\n"
    )
    monkeypatch.delenv(BENCH_PHASE_ENV, raising=False)  # no export
    r = run_match(
        tag="l4_no_export",
        eng_a=EngineConfig(name="Nabla-A", kind="nabla", options={"Level": 1}),
        eng_b=EngineConfig(name="Nabla-B", kind="nabla", options={"Level": 1}),
        level=1,
        book=book,
        seed=1,
        rounds=1,
        elo0=0.0,
        elo1=5.0,
        alpha=0.05,
        beta=0.05,
        elo_model="normalized",
        label="l4",
        opening_order="sequential",
        confirmatory=False,
        expected_param_hash=ph_a,
        expected_hashes_by_engine={"Nabla-A": ph_a, "Nabla-B": ph_b},
        do_replay=False,
        abort_on_structural_fail=False,
        write_summary_json=False,
        registered=True,
        inject={"stdout": stdout, "pgn": pgn, "log": log},
    )
    # Inject + registered → export_refused_nonreal_run takes precedence.
    assert r["usable"] is False
    assert r["gsprt"]["stopped_reason"] in (
        "pgn_export_missing",
        "export_refused_nonreal_run",
    )


def test_export_refused_nonreal_inject(tmp_path: pathlib.Path, monkeypatch) -> None:
    """PL C: inject/empty run must not export to the registered store."""
    from harness.config import EngineConfig
    from harness.match import BENCH_PHASE_ENV, registered_pgn_store_root, run_match

    book = tmp_path / "book.pgn"
    book.write_text('[Event "o"]\n[Result "*"]\n\n1. e4 *\n', encoding="utf-8")
    ph = "aaaaaaaaaaaaaaaa"
    monkeypatch.setenv(BENCH_PHASE_ENV, "3")
    before = set(registered_pgn_store_root().glob("*.pgn.zst")) if registered_pgn_store_root().exists() else set()
    r = run_match(
        tag="c_refuse_inject",
        eng_a=EngineConfig(name="Nabla-A", kind="nabla", options={"Level": 1}),
        eng_b=EngineConfig(name="Nabla-B", kind="nabla", options={"Level": 1}),
        level=1,
        book=book,
        seed=1,
        rounds=1,
        elo0=-1000,
        elo1=1000,
        alpha=0.05,
        beta=0.05,
        elo_model="normalized",
        label="probe",
        opening_order="sequential",
        confirmatory=False,
        expected_param_hash=ph,
        expected_hashes_by_engine={"Nabla-A": ph, "Nabla-B": "bbbbbbbbbbbbbbbb"},
        do_replay=False,
        abort_on_structural_fail=False,
        write_summary_json=False,
        registered=True,
        inject={
            "stdout": (
                "Games: 2, Wins: 1, Losses: 1, Draws: 0\n"
                "Ptnml(0-2): [0, 1, 0, 1, 0]\n"
                "LLR: -nan (nan%) (-2.94, 2.94) [-1000.00, 1000.00]\n"
                "Finished match\n"
            ),
            "pgn": "",
            "log": "\n".join(
                [
                    "0 Nabla-A <--- position startpos",
                    "0 Nabla-A <--- go nodes 1000000000",
                    _tel_line("Nabla-A", 1, ph),
                    "0 Nabla-A ---> bestmove e2e4",
                    "0 Nabla-B <--- position startpos moves e2e4",
                    "0 Nabla-B <--- go nodes 1000000000",
                    _tel_line("Nabla-B", 1, "bbbbbbbbbbbbbbbb"),
                    "0 Nabla-B ---> bestmove e7e5",
                ]
            ),
        },
    )
    assert r["usable"] is False
    assert r["gsprt"]["stopped_reason"] == "export_refused_nonreal_run"
    assert r["pgn"].get("pgn_export") is None
    after = set(registered_pgn_store_root().glob("*.pgn.zst")) if registered_pgn_store_root().exists() else set()
    assert after == before


def test_l2_h5_wrapper_keeps_existing_invalid(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """L2: wrapper must not clobber a detailed INVALID already written by run_match."""
    import argparse
    from datetime import datetime, timezone

    import run_harness as rh

    run_started_at = datetime.now(timezone.utc).isoformat()
    detailed = {
        "usable": False,
        "invalid": True,
        "invalid_reason": "structural_fail",
        "run_started_at": run_started_at,
        "gsprt": {"stopped_reason": "structural_fail", "ptnml": [0, 0, 1, 0, 0]},
        "structural": {"passed": False, "failures": ["x"]},
        "keys_marker": 48,
    }
    inv = rh.RUN_DIR / "h5_confirmatory.INVALID.json"
    inv.write_text(json.dumps(detailed, indent=2) + "\n", encoding="utf-8")
    (rh.ART_DIR / "h5_confirmatory").mkdir(parents=True, exist_ok=True)
    (rh.ART_DIR / "h5_confirmatory" / "h5_confirmatory.INVALID.json").write_text(
        inv.read_text(encoding="utf-8"), encoding="utf-8"
    )

    def raising(**kwargs):  # noqa: ANN003
        # Mirror run_match writing THIS run's INVALID before raising.
        payload = dict(detailed)
        payload["run_started_at"] = kwargs.get("run_started_at", run_started_at)
        inv.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        raise RuntimeError("post-match boom")

    monkeypatch.setattr(rh, "run_match", raising)
    monkeypatch.setattr(
        rh,
        "_require_clean_pinned_tree",
        lambda _sha: {
            "harness_commit_sha": "abc",
            "harness_tree_dirty": False,
            "harness_dirty_paths_sample": [],
            "harness_commit_expected_pin": "abc",
            "harness_commit_matches_pin": True,
        },
    )
    monkeypatch.setattr(
        rh,
        "require_fastchess_183",
        lambda **_k: {"fastchess_version": "1.8.3", "fastchess_sha256_ok": True},
    )
    monkeypatch.setattr(rh, "_load_tuned_validated", lambda _p: {"Param_mu_n": 41})
    monkeypatch.setattr(rh, "_ensure_shuffles", lambda: None)
    monkeypatch.setattr(rh, "_param_hash", lambda: "baselinehash")
    monkeypatch.setattr(rh, "param_hash_for_options", lambda *_a, **_k: "tunedhash")
    monkeypatch.setattr(
        rh,
        "require_h5_ready",
        lambda: {
            "param_hash": "tunedhash",
            "game_screened_builds_k": 1,
            "commit": "abc",
            "tuned_uci_path": "/tmp/x",
            "selection_rule": "t",
            "selection_rule_declared_before_first_fit": True,
            "f1_or_tsat_trip_blocks_h5": False,
        },
    )
    try:
        rh.cmd_run_h5(
            argparse.Namespace(
                tuned=pathlib.Path("/tmp/fake_tuned.uci"),
                expected_harness_sha="abc",
                rounds=None,
            )
        )
        raise AssertionError("expected SystemExit")
    except SystemExit as exc:
        assert exc.code == 1
    kept = json.loads(inv.read_text(encoding="utf-8"))
    assert kept.get("keys_marker") == 48
    assert kept.get("gsprt", {}).get("stopped_reason") == "structural_fail"
    assert kept.get("wrapper_exception_type") == "RuntimeError"
    assert "boom" in str(kept.get("wrapper_exception_message"))


def test_f4_stale_invalid_not_annotated(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """F4: stale INVALID from an earlier run must not take the new run's reason."""
    import argparse

    import run_harness as rh

    stale = {
        "usable": False,
        "invalid": True,
        "invalid_reason": "stale_structural",
        "run_started_at": "2000-01-01T00:00:00+00:00",
        "keys_marker": "stale",
    }
    inv = rh.RUN_DIR / "h5_confirmatory.INVALID.json"
    inv.write_text(json.dumps(stale, indent=2) + "\n", encoding="utf-8")
    (rh.ART_DIR / "h5_confirmatory").mkdir(parents=True, exist_ok=True)
    (rh.ART_DIR / "h5_confirmatory" / "h5_confirmatory.INVALID.json").write_text(
        inv.read_text(encoding="utf-8"), encoding="utf-8"
    )

    def raising(**kwargs):  # noqa: ANN003
        raise RuntimeError("fresh boom")

    monkeypatch.setattr(rh, "run_match", raising)
    monkeypatch.setattr(
        rh,
        "_require_clean_pinned_tree",
        lambda _sha: {
            "harness_commit_sha": "abc",
            "harness_tree_dirty": False,
            "harness_dirty_paths_sample": [],
            "harness_commit_expected_pin": "abc",
            "harness_commit_matches_pin": True,
        },
    )
    monkeypatch.setattr(
        rh,
        "require_fastchess_183",
        lambda **_k: {"fastchess_version": "1.8.3", "fastchess_sha256_ok": True},
    )
    monkeypatch.setattr(rh, "_load_tuned_validated", lambda _p: {"Param_mu_n": 41})
    monkeypatch.setattr(rh, "_ensure_shuffles", lambda: None)
    monkeypatch.setattr(rh, "_param_hash", lambda: "baselinehash")
    monkeypatch.setattr(rh, "param_hash_for_options", lambda *_a, **_k: "tunedhash")
    monkeypatch.setattr(
        rh,
        "require_h5_ready",
        lambda: {
            "param_hash": "tunedhash",
            "game_screened_builds_k": 1,
            "commit": "abc",
            "tuned_uci_path": "/tmp/x",
            "selection_rule": "t",
            "selection_rule_declared_before_first_fit": True,
            "f1_or_tsat_trip_blocks_h5": False,
        },
    )
    try:
        rh.cmd_run_h5(
            argparse.Namespace(
                tuned=pathlib.Path("/tmp/fake_tuned.uci"),
                expected_harness_sha="abc",
                rounds=None,
            )
        )
        raise AssertionError("expected SystemExit")
    except SystemExit as exc:
        assert exc.code == 1
    fresh = json.loads(inv.read_text(encoding="utf-8"))
    assert fresh.get("keys_marker") != "stale"
    assert "fresh boom" in str(fresh.get("invalid_reason") or fresh.get("exception_message") or "")
    assert fresh.get("wrapper_exception_type") is None
    assert fresh.get("run_started_at") != stale["run_started_at"]


def test_f3_refuse_symlink_export_components(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """F3: refuse when nabla or nabla/pgn is a symlink (lstat, not resolve)."""
    import harness.match as match_mod
    from harness.match import compress_cull, ensure_pgn_export_ready

    mount = tmp_path / "mount"
    mount.mkdir()
    real_nabla = tmp_path / "real_nabla"
    real_nabla.mkdir()
    (real_nabla / "pgn").mkdir()
    # Symlinked nabla/
    (mount / "nabla").symlink_to(real_nabla)
    monkeypatch.setattr(match_mod, "_STORE_ROOT_OVERRIDE", mount)
    monkeypatch.setattr(match_mod, "DEFAULT_PGN_EXPORT_DIR", mount / "nabla" / "pgn")
    try:
        ensure_pgn_export_ready(registered=True)
        raise AssertionError("expected refuse symlinked nabla")
    except RuntimeError as exc:
        assert "symlink" in str(exc).lower()

    # Symlinked nabla/pgn
    mount2 = tmp_path / "mount2"
    mount2.mkdir()
    (mount2 / "nabla").mkdir()
    real_pgn = tmp_path / "real_pgn"
    real_pgn.mkdir()
    (mount2 / "nabla" / "pgn").symlink_to(real_pgn)
    monkeypatch.setattr(match_mod, "_STORE_ROOT_OVERRIDE", mount2)
    monkeypatch.setattr(match_mod, "DEFAULT_PGN_EXPORT_DIR", mount2 / "nabla" / "pgn")
    try:
        ensure_pgn_export_ready(registered=True)
        raise AssertionError("expected refuse symlinked nabla/pgn")
    except RuntimeError as exc:
        assert "symlink" in str(exc).lower()

    pgn = tmp_path / "sy.pgn"
    pgn.write_text('[Event "t"]\n\n1. e4 *\n', encoding="utf-8")
    try:
        compress_cull(
            pgn,
            "pgn",
            run_id="sy",
            phase=3,
            export_dir=None,
            require_registered_store=True,
        )
        raise AssertionError("expected compress_cull to refuse symlink path")
    except RuntimeError as exc:
        assert "symlink" in str(exc).lower()


def test_f5_unregistered_phase3_no_implicit_store_export(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """F5: unregistered phase-3 with no dir must not export to the store."""
    from harness.match import (
        BENCH_PHASE_ENV,
        compress_cull,
        registered_pgn_store_root,
        resolve_pgn_export_dir,
    )

    monkeypatch.setenv(BENCH_PHASE_ENV, "3")
    monkeypatch.delenv("NABLA_PGN_EXPORT_DIR", raising=False)
    assert resolve_pgn_export_dir(None) is None

    store = registered_pgn_store_root()
    before = set(store.glob("*.pgn.zst")) if store.exists() else set()
    pgn = tmp_path / "f5.pgn"
    pgn.write_text('[Event "t"]\n\n1. e4 e5 *\n', encoding="utf-8")
    meta = compress_cull(
        pgn,
        "pgn",
        run_id="f5_no_dir",
        phase=3,
        export_dir=None,
        require_registered_store=False,
        allow_export=True,
    )
    assert meta.get("pgn_export") is None
    assert meta.get("pgn_export_skipped") == "export_dir_not_configured"
    after = set(store.glob("*.pgn.zst")) if store.exists() else set()
    assert after == before


def test_f6_unregistered_no_mkdir_p_export_dir(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """F6: unregistered runs require an existing export dir (no mkdir -p)."""
    from harness.match import compress_cull, ensure_pgn_export_ready

    missing = tmp_path / "no_such_export"
    try:
        ensure_pgn_export_ready(registered=False, export_dir=missing)
        raise AssertionError("expected refuse missing unregistered export dir")
    except RuntimeError as exc:
        assert "exist" in str(exc).lower() or "mkdir" in str(exc).lower()
    assert not missing.exists()

    pgn = tmp_path / "u.pgn"
    pgn.write_text('[Event "t"]\n\n1. e4 *\n', encoding="utf-8")
    try:
        compress_cull(
            pgn,
            "pgn",
            run_id="u",
            phase=3,
            export_dir=missing,
            require_registered_store=False,
        )
        raise AssertionError("expected compress_cull refuse missing dir")
    except RuntimeError as exc:
        assert "exist" in str(exc).lower() or "mkdir" in str(exc).lower()
    assert not missing.exists()

    existing = tmp_path / "ok_export"
    existing.mkdir()
    got = ensure_pgn_export_ready(registered=False, export_dir=existing)
    from harness.match import _norm_path

    assert got == _norm_path(existing)


def test_la_reject_dotdot_export_escape(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """L-a: export_dir with ``..`` is refused; no dir created outside the store."""
    import harness.match as match_mod
    from harness.match import ensure_pgn_export_ready

    mount = tmp_path / "mount"
    mount.mkdir()
    store = mount / "nabla" / "pgn"
    monkeypatch.setattr(match_mod, "_STORE_ROOT_OVERRIDE", mount)
    monkeypatch.setattr(match_mod, "DEFAULT_PGN_EXPORT_DIR", store)
    escape = store / ".." / ".." / ".." / "store_real" / "escape"
    assert ".." in escape.parts
    before = list(tmp_path.rglob("*"))
    try:
        ensure_pgn_export_ready(registered=True, export_dir=escape)
        raise AssertionError("expected refuse '..' escape path")
    except RuntimeError as exc:
        msg = str(exc).lower()
        assert ".." in msg or "under" in msg or "store" in msg
    after = list(tmp_path.rglob("*"))
    assert not (tmp_path / "store_real").exists()
    assert after == before or not any(
        p.name == "escape" for p in after if p.is_dir()
    )


def test_lc_refuse_symlinked_mount_or_ancestor(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """L-c: refuse when the store mount itself (or an ancestor) is a symlink."""
    import harness.match as match_mod
    from harness.match import ensure_pgn_export_ready

    real_mount = tmp_path / "real_mount"
    real_mount.mkdir()
    link_parent = tmp_path / "link_parent"
    link_parent.mkdir()
    linked_mount = link_parent / "store_link"
    linked_mount.symlink_to(real_mount)
    standin = linked_mount / "nabla" / "pgn"
    monkeypatch.setattr(match_mod, "_STORE_ROOT_OVERRIDE", linked_mount)
    monkeypatch.setattr(match_mod, "DEFAULT_PGN_EXPORT_DIR", standin)
    try:
        ensure_pgn_export_ready(registered=True)
        raise AssertionError("expected refuse symlinked mount")
    except RuntimeError as exc:
        assert "symlink" in str(exc).lower()

    # Ancestor symlink: …/sym_anc/mount where sym_anc is a symlink.
    real_anc = tmp_path / "real_anc"
    real_anc.mkdir()
    (real_anc / "mount").mkdir()
    sym_anc = tmp_path / "sym_anc"
    sym_anc.symlink_to(real_anc)
    mount2 = sym_anc / "mount"
    standin2 = mount2 / "nabla" / "pgn"
    monkeypatch.setattr(match_mod, "_STORE_ROOT_OVERRIDE", mount2)
    monkeypatch.setattr(match_mod, "DEFAULT_PGN_EXPORT_DIR", standin2)
    try:
        ensure_pgn_export_ready(registered=True)
        raise AssertionError("expected refuse symlinked ancestor")
    except RuntimeError as exc:
        assert "symlink" in str(exc).lower()


def test_ld_unregistered_export_under_store_refused(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """L-d: unregistered run with export dir inside the store root is refused."""
    import harness.match as match_mod
    from harness.match import ensure_pgn_export_ready

    mount = tmp_path / "mount"
    mount.mkdir()
    store = mount / "nabla" / "pgn"
    store.mkdir(parents=True)
    monkeypatch.setattr(match_mod, "_STORE_ROOT_OVERRIDE", mount)
    monkeypatch.setattr(match_mod, "DEFAULT_PGN_EXPORT_DIR", store)
    try:
        ensure_pgn_export_ready(registered=False, export_dir=store)
        raise AssertionError("expected refuse unregistered-under-store")
    except RuntimeError as exc:
        assert "registered store" in str(exc).lower() or "refused" in str(exc).lower()
    nested = store / "subdir"
    nested.mkdir()
    try:
        ensure_pgn_export_ready(registered=False, export_dir=nested)
        raise AssertionError("expected refuse nested under store")
    except RuntimeError as exc:
        assert "registered store" in str(exc).lower() or "refused" in str(exc).lower()


def test_lb_unregistered_invalid_does_not_export(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """L-b: unregistered INVALID run must not export its PGN."""
    from harness.config import EngineConfig
    from harness import match as match_mod
    from harness.match import BENCH_PHASE_ENV, run_match

    export_dir = tmp_path / "expl_export"
    export_dir.mkdir()
    monkeypatch.setenv(BENCH_PHASE_ENV, "3")
    monkeypatch.setenv("NABLA_PGN_EXPORT_DIR", str(export_dir))
    # Allow inject past the nonreal refuse so L-b's unregistered-invalid path runs.
    monkeypatch.setattr(match_mod, "export_refused_nonreal_reason", lambda **_k: None)

    book = tmp_path / "book.pgn"
    book.write_text('[Event "o"]\n[Result "*"]\n\n1. e4 *\n', encoding="utf-8")
    ph = "aaaaaaaaaaaaaaaa"
    # Hash mismatch → structural FAIL (INVALID), still writes a PGN via inject.
    pgn = (
        '[Event "a"]\n[White "Nabla-A"]\n[Black "Nabla-B"]\n[Result "1-0"]\n\n'
        "1. e4 e5 1-0\n"
    )
    log = "\n".join(
        [
            "0 Nabla-A <--- position startpos",
            "0 Nabla-A <--- go nodes 1000000000",
            _tel_line("Nabla-A", 1, ph),
            "0 Nabla-A ---> bestmove e2e4",
            "0 Nabla-B <--- position startpos moves e2e4",
            "0 Nabla-B <--- go nodes 1000000000",
            _tel_line("Nabla-B", 1, "bbbbbbbbbbbbbbbb"),
            "0 Nabla-B ---> bestmove e7e5",
        ]
    )
    stdout = (
        "Games: 1, Wins: 1, Losses: 0, Draws: 0\n"
        "Ptnml(0-2): [0, 0, 0, 0, 1]\n"
        "LLR: 0.00 (0.0%) (-2.94, 2.94) [0.00, 5.00]\n"
        "Finished match\n"
    )
    before = set(export_dir.glob("*"))
    r = run_match(
        tag="lb_no_export",
        eng_a=EngineConfig(name="Nabla-A", kind="nabla", options={"Level": 1}),
        eng_b=EngineConfig(name="Nabla-B", kind="nabla", options={"Level": 1}),
        level=1,
        book=book,
        seed=1,
        rounds=1,
        elo0=0.0,
        elo1=5.0,
        alpha=0.05,
        beta=0.05,
        elo_model="normalized",
        label="exploratory",
        opening_order="sequential",
        confirmatory=False,
        expected_param_hash=ph,
        expected_hashes_by_engine={"Nabla-A": ph, "Nabla-B": "deadbeefdeadbeef"},
        do_replay=False,
        abort_on_structural_fail=False,
        write_summary_json=False,
        registered=False,
        inject={"stdout": stdout, "pgn": pgn, "log": log},
    )
    assert r["usable"] is False
    assert r["pgn"].get("pgn_export") is None
    assert r["pgn"].get("pgn_export_skipped") == "export_refused_unregistered_invalid"
    assert set(export_dir.glob("*")) == before


def test_l1_unregistered_sprt_invalid_does_not_export(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """L1: refuse unregistered export after a final SPRT INVALID verdict.

    Distinct A/B param hashes (both expected) so only the SPRT/ΔLLR verdict
    invalidates — not a structural hash mismatch.
    """
    from harness.config import EngineConfig
    from harness import match as match_mod
    from harness.match import BENCH_PHASE_ENV, run_match

    export_dir = tmp_path / "sprt_export"
    export_dir.mkdir()
    monkeypatch.setenv(BENCH_PHASE_ENV, "3")
    monkeypatch.setenv("NABLA_PGN_EXPORT_DIR", str(export_dir))
    monkeypatch.setattr(match_mod, "export_refused_nonreal_reason", lambda **_k: None)

    book = tmp_path / "book.pgn"
    book.write_text(
        '[Event "o1"]\n[Result "*"]\n\n1. e4 *\n\n'
        '[Event "o2"]\n[Result "*"]\n\n1. d4 *\n',
        encoding="utf-8",
    )
    ph_a, ph_b = "aaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbb"
    assert ph_a != ph_b
    pgn = (
        '[Event "a"]\n[White "Nabla-A"]\n[Black "Nabla-B"]\n[Result "1/2-1/2"]\n\n'
        "1. e4 e5 1/2-1/2\n"
    )
    log = "\n".join(
        [
            "0 Nabla-A <--- position startpos",
            "0 Nabla-A <--- go nodes 1000000000",
            _tel_line("Nabla-A", 1, ph_a),
            "0 Nabla-A ---> bestmove e2e4",
            "0 Nabla-B <--- position startpos moves e2e4",
            "0 Nabla-B <--- go nodes 1000000000",
            _tel_line("Nabla-B", 1, ph_b),
            "0 Nabla-B ---> bestmove e7e5",
        ]
    )
    # Continue before cap (1 game, rounds=2) → SPRT INVALID (ΔLLR / continue).
    stdout = (
        "Games: 1, Wins: 0, Losses: 0, Draws: 1\n"
        "Ptnml(0-2): [0, 0, 1, 0, 0]\n"
        "LLR: -0.26 (0.0%) (-2.94, 2.94) [0.00, 5.00]\n"
        "Finished match\n"
    )
    before = set(export_dir.glob("*"))
    r = run_match(
        tag="l1_sprt_no_export",
        eng_a=EngineConfig(name="Nabla-A", kind="nabla", options={"Level": 1}),
        eng_b=EngineConfig(name="Nabla-B", kind="nabla", options={"Level": 1}),
        level=1,
        book=book,
        seed=1,
        rounds=2,
        elo0=0.0,
        elo1=5.0,
        alpha=0.05,
        beta=0.05,
        elo_model="normalized",
        label="exploratory",
        opening_order="sequential",
        confirmatory=False,
        expected_param_hash=ph_a,
        expected_hashes_by_engine={"Nabla-A": ph_a, "Nabla-B": ph_b},
        do_replay=False,
        abort_on_structural_fail=False,
        write_summary_json=False,
        registered=False,
        inject={"stdout": stdout, "pgn": pgn, "log": log},
    )
    assert r["usable"] is False
    # Distinct expected hashes matched — no structural hash-mismatch failure.
    fail_blob = json.dumps(r.get("structural") or {})
    assert "param_hash" not in fail_blob.lower()
    assert "hash mismatch" not in fail_blob.lower()
    reason = str(r["gsprt"].get("stopped_reason") or "")
    assert reason.startswith("sprt_") and reason.endswith("_error"), reason
    assert r["pgn"].get("pgn_export") is None
    assert r["pgn"].get("pgn_export_skipped") == "export_refused_unregistered_invalid"
    assert set(export_dir.glob("*")) == before
    assert list(export_dir.iterdir()) == [], "no export file may exist"


@pytest.mark.parametrize(
    "probe_kind",
    [
        "os.stat",
        "os.lstat",
        "os.listdir",
        "os.scandir",
        "os.mkdir",
        "os.access",
        "Path.exists",
        "Path.is_dir",
        "Path.resolve",
        "Path.stat",
        "builtins.open",
    ],
)
def test_m1_per_call_store_guard_probes(probe_kind: str, tmp_path: pathlib.Path) -> None:
    """M1: each FS entry point aborts on a fake guarded prefix (never real store)."""
    import subprocess

    fake_root = tmp_path / "fake_store_guard"
    fake_root.mkdir()
    guard = str(fake_root.resolve())
    tests_dir = ROOT / "tools" / "benchmark" / "tests"
    probe = tests_dir / f"_tmp_m1_probe_{probe_kind.replace('.', '_')}.py"
    probe.write_text(
        f'''
import os
import pathlib

FAKE = {guard!r}

def test_probe_{probe_kind.replace(".", "_")}():
    kind = {probe_kind!r}
    if kind == "os.stat":
        os.stat(FAKE)
    elif kind == "os.lstat":
        os.lstat(FAKE)
    elif kind == "os.listdir":
        os.listdir(FAKE)
    elif kind == "os.scandir":
        next(os.scandir(FAKE), None)
    elif kind == "os.mkdir":
        os.mkdir(os.path.join(FAKE, "nested_probe"))
    elif kind == "os.access":
        os.access(FAKE, os.R_OK)
    elif kind == "Path.exists":
        pathlib.Path(FAKE).exists()
    elif kind == "Path.is_dir":
        pathlib.Path(FAKE).is_dir()
    elif kind == "Path.resolve":
        pathlib.Path(FAKE).resolve(strict=False)
    elif kind == "Path.stat":
        pathlib.Path(FAKE).stat()
    elif kind == "builtins.open":
        open(os.path.join(FAKE, "probe.txt"), "w").close()
    else:
        raise AssertionError(kind)
''',
        encoding="utf-8",
    )
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT / "tools" / "benchmark"),
        "NABLA_TEST_GUARD_PREFIX": guard,
    }
    try:
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                str(probe),
                "-p",
                "no:cacheprovider",
                "-q",
                "--tb=line",
            ],
            cwd=str(ROOT / "tools" / "benchmark"),
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
    finally:
        probe.unlink(missing_ok=True)
    combined = (proc.stdout or "") + (proc.stderr or "")
    assert proc.returncode != 0, combined
    assert (
        "session store guard" in combined.lower()
        or "registered path" in combined.lower()
        or "guard:" in combined.lower()
    ), combined


def test_m2_norm_path_is_lexical_no_resolve(tmp_path: pathlib.Path) -> None:
    """M2: _norm_path uses abspath/normpath only — never Path.resolve."""
    from harness.match import _norm_path

    target = tmp_path / "a" / "b"
    target.mkdir(parents=True)
    link = tmp_path / "link"
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("symlink unsupported")
    # Lexical: keeps the link name; resolve() would collapse to target.
    got = _norm_path(link / "c")
    assert "link" in str(got)
    assert str(got) == os.path.normpath(os.path.abspath(str(link / "c")))


def _init_tmp_evidence_repos(tmp_path: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path]:
    """Create a work clone + bare origin for bench/evidence tests (tmp only)."""
    import subprocess

    bare = tmp_path / "origin.git"
    work = tmp_path / "work"
    subprocess.check_call(["git", "init", "--bare", str(bare)])
    subprocess.check_call(["git", "init", str(work)])
    subprocess.check_call(
        ["git", "-C", str(work), "remote", "add", "origin", str(bare)]
    )
    subprocess.check_call(
        ["git", "-C", str(work), "config", "user.email", "t@example.com"]
    )
    subprocess.check_call(
        ["git", "-C", str(work), "config", "user.name", "Test"]
    )
    (work / "README").write_text("seed\n", encoding="utf-8")
    subprocess.check_call(["git", "-C", str(work), "add", "README"])
    subprocess.check_call(["git", "-C", str(work), "commit", "-m", "seed"])
    # Seed main on bare so origin exists; evidence branch created by script/tests.
    subprocess.check_call(
        ["git", "-C", str(work), "branch", "-M", "main"]
    )
    subprocess.check_call(
        ["git", "-C", str(work), "push", "-u", "origin", "main"]
    )
    return work, bare


def _commit_evidence_blob(
    work: pathlib.Path,
    *,
    run_id: str,
    payload: bytes,
    push: bool = True,
) -> tuple[str, str, pathlib.Path]:
    """Create orphan bench/evidence with one blob; optionally push to origin."""
    import hashlib
    import subprocess

    rel = f"evidence/{run_id}/{run_id}.pgn.zst"
    subprocess.check_call(
        ["git", "-C", str(work), "checkout", "--orphan", "bench/evidence"]
    )
    # Clear index if needed.
    files = subprocess.check_output(
        ["git", "-C", str(work), "ls-files"], text=True
    ).strip()
    if files:
        subprocess.check_call(["git", "-C", str(work), "rm", "-rf", "-q", "."])
    dest = work / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(payload)
    subprocess.check_call(["git", "-C", str(work), "add", "--", rel])
    subprocess.check_call(
        ["git", "-C", str(work), "commit", "-m", f"evidence: {run_id}"]
    )
    commit = subprocess.check_output(
        ["git", "-C", str(work), "rev-parse", "HEAD"], text=True
    ).strip()
    blob_sha = hashlib.sha256(payload).hexdigest()
    if push:
        subprocess.check_call(
            [
                "git",
                "-C",
                str(work),
                "push",
                "origin",
                f"{commit}:refs/heads/bench/evidence",
            ]
        )
    return commit, blob_sha, dest


def test_dual_write_store_and_pending(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """Dual-write (a): store export + PENDING evidence staging (tmp only)."""
    import harness.match as match_mod
    from harness.match import EVIDENCE_STATUS_PENDING, compress_cull

    mount = tmp_path / "ev_mount"
    mount.mkdir()
    store = mount / "nabla" / "pgn"
    monkeypatch.setattr(match_mod, "_STORE_ROOT_OVERRIDE", mount)
    monkeypatch.setattr(match_mod, "DEFAULT_PGN_EXPORT_DIR", store)
    assert match_mod.ART_DIR.is_dir()

    pgn = tmp_path / "dual.pgn"
    pgn.write_text('[Event "dual"]\n\n1. e4 e5 *\n', encoding="utf-8")
    meta = compress_cull(
        pgn,
        "pgn",
        run_id="dual_run",
        phase=3,
        require_registered_store=True,
    )
    assert meta.get("pgn_export")
    assert pathlib.Path(meta["pgn_export"]).is_file()
    assert meta.get("evidence_status") == EVIDENCE_STATUS_PENDING
    assert meta.get("evidence_store_sha256") == meta.get("pgn_export_sha256")
    staging = pathlib.Path(meta["evidence_staging_path"])
    assert staging.is_file()
    assert staging.read_bytes() == pathlib.Path(meta["pgn_export"]).read_bytes()


def test_f1_finalize_promotes_usable_json(tmp_path: pathlib.Path, monkeypatch) -> None:
    """F1: finalized usable run writes <stem>.json and removes .INVALID.json."""
    import hashlib
    import run_harness as rh

    work, _bare = _init_tmp_evidence_repos(tmp_path)
    payload = b"f1-usable-payload\n"
    store = tmp_path / "fake_store" / "nabla" / "pgn"
    store.mkdir(parents=True)
    run_id = "f1_ok"
    export = store / f"{run_id}.pgn.zst"
    export.write_bytes(payload)
    store_sha = hashlib.sha256(payload).hexdigest()
    commit, _blob, _ = _commit_evidence_blob(
        work, run_id=run_id, payload=payload, push=True
    )
    runs = tmp_path / "result_out"
    runs.mkdir()
    invalid = runs / "f1_ok.INVALID.json"
    body = {
        "registered": True,
        "usable": False,
        "invalid": True,
        "invalid_reason": "evidence_pending_finalize",
        "structural": {"passed": False, "failures": ["evidence_pending_finalize"]},
        "post": {"ok": True},
        "pgn": {
            "evidence_status": "PENDING",
            "evidence_store_sha256": store_sha,
            "pgn_export_sha256": store_sha,
            "pgn_export": str(export),
        },
    }
    invalid.write_text(json.dumps(body), encoding="utf-8")
    ns = type(
        "NS",
        (),
        {
            "result_json": invalid,
            "repo": work,
            "run_id": run_id,
            "branch_commit_sha": commit,
            "remote": "origin",
        },
    )()
    rh.cmd_finalize_evidence(ns)
    usable = runs / "f1_ok.json"
    assert usable.is_file()
    assert not invalid.exists()
    data = json.loads(usable.read_text(encoding="utf-8"))
    assert data["usable"] is True
    assert data["pgn"]["evidence_status"] == "FINALIZED"


def test_f1_finalize_keeps_invalid_on_other_failure(
    tmp_path: pathlib.Path,
) -> None:
    """F1: other structural failures remain INVALID with ok:false."""
    import hashlib
    import subprocess

    import run_harness as rh

    work, _bare = _init_tmp_evidence_repos(tmp_path)
    payload = b"f1-still-invalid\n"
    store = tmp_path / "fake_store" / "nabla" / "pgn"
    store.mkdir(parents=True)
    run_id = "f1_bad"
    export = store / f"{run_id}.pgn.zst"
    export.write_bytes(payload)
    store_sha = hashlib.sha256(payload).hexdigest()
    commit, _, _ = _commit_evidence_blob(
        work, run_id=run_id, payload=payload, push=True
    )
    runs = tmp_path / "result_out"
    runs.mkdir()
    invalid = runs / "f1_bad.INVALID.json"
    body = {
        "registered": True,
        "usable": False,
        "invalid": True,
        "invalid_reason": "evidence_pending_finalize",
        "structural": {
            "passed": False,
            "failures": ["evidence_pending_finalize", "budget_exhausted"],
        },
        "post": {"ok": True},
        "pgn": {
            "evidence_status": "PENDING",
            "evidence_store_sha256": store_sha,
            "pgn_export_sha256": store_sha,
            "pgn_export": str(export),
        },
    }
    invalid.write_text(json.dumps(body), encoding="utf-8")
    try:
        rh.cmd_finalize_evidence(
            type(
                "NS",
                (),
                {
                    "result_json": invalid,
                    "repo": work,
                    "run_id": run_id,
                    "branch_commit_sha": commit,
                    "remote": "origin",
                },
            )()
        )
        raise AssertionError("expected nonzero exit")
    except SystemExit as exc:
        assert exc.code == 1
    assert invalid.is_file()
    assert not (runs / "f1_bad.json").exists()
    data = json.loads(invalid.read_text(encoding="utf-8"))
    assert data["usable"] is False
    assert data["invalid"] is True
    assert "budget_exhausted" in data["structural"]["failures"]


def test_f2_finalize_rejects_bad_commits_and_accepts_good(
    tmp_path: pathlib.Path,
) -> None:
    """F2: nonexistent / wrong-branch / blob mismatch / wrong path / good case."""
    import hashlib

    from harness.match import EVIDENCE_STATUS_FAILED, EVIDENCE_STATUS_FINALIZED, finalize_evidence

    work, _bare = _init_tmp_evidence_repos(tmp_path)
    payload = b"f2-good\n"
    other = b"f2-other\n"
    store = tmp_path / "fake_store" / "nabla" / "pgn"
    store.mkdir(parents=True)
    run_id = "f2_run"
    export = store / f"{run_id}.pgn.zst"
    export.write_bytes(payload)
    store_sha = hashlib.sha256(payload).hexdigest()
    commit, _, _ = _commit_evidence_blob(
        work, run_id=run_id, payload=payload, push=True
    )
    base = {
        "registered": True,
        "structural": {"passed": False, "failures": ["evidence_pending_finalize"]},
        "post": {"ok": True},
        "pgn": {
            "evidence_status": "PENDING",
            "evidence_store_sha256": store_sha,
            "pgn_export_sha256": store_sha,
            "pgn_export": str(export),
        },
    }
    # Nonexistent commit.
    bad = finalize_evidence(
        dict(base, pgn=dict(base["pgn"])),
        repo=work,
        run_id=run_id,
        branch_commit_sha="deadbeef" * 5,
    )
    assert bad["pgn"]["evidence_status"] == EVIDENCE_STATUS_FAILED
    assert "commit_not_found" in str(bad.get("invalid_reason"))

    # Commit not on bench/evidence (main tip).
    main_sha = (
        __import__("subprocess")
        .check_output(["git", "-C", str(work), "rev-parse", "main"], text=True)
        .strip()
    )
    bad2 = finalize_evidence(
        dict(base, pgn=dict(base["pgn"])),
        repo=work,
        run_id=run_id,
        branch_commit_sha=main_sha,
    )
    assert bad2["pgn"]["evidence_status"] == EVIDENCE_STATUS_FAILED
    assert "not_on_local_branch" in str(bad2.get("invalid_reason"))

    # Blob mismatch (store file altered).
    export.write_bytes(other)
    bad3 = finalize_evidence(
        dict(base, pgn=dict(base["pgn"])),
        repo=work,
        run_id=run_id,
        branch_commit_sha=commit,
    )
    assert bad3["invalid_reason"] == "evidence_finalize_sha_mismatch"
    export.write_bytes(payload)

    # Wrong path / run_id (blob missing at evidence/<id>/...).
    bad4 = finalize_evidence(
        dict(base, pgn=dict(base["pgn"])),
        repo=work,
        run_id="wrong_id",
        branch_commit_sha=commit,
    )
    assert "blob_path_missing" in str(bad4.get("invalid_reason"))

    # Unpushed commit: create a second local-only evidence commit.
    payload2 = b"f2-unpushed\n"
    export2 = store / "f2_unpushed.pgn.zst"
    export2.write_bytes(payload2)
    sha2 = hashlib.sha256(payload2).hexdigest()
    # Amend a new commit on local branch without pushing.
    rel = "evidence/f2_unpushed/f2_unpushed.pgn.zst"
    dest = work / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(payload2)
    import subprocess

    subprocess.check_call(["git", "-C", str(work), "add", "--", rel])
    subprocess.check_call(
        ["git", "-C", str(work), "commit", "-m", "evidence: f2_unpushed"]
    )
    unpushed = subprocess.check_output(
        ["git", "-C", str(work), "rev-parse", "HEAD"], text=True
    ).strip()
    bad5 = finalize_evidence(
        {
            "registered": True,
            "structural": {"passed": False, "failures": ["evidence_pending_finalize"]},
            "post": {"ok": True},
            "pgn": {
                "evidence_status": "PENDING",
                "evidence_store_sha256": sha2,
                "pgn_export": str(export2),
            },
        },
        repo=work,
        run_id="f2_unpushed",
        branch_commit_sha=unpushed,
    )
    assert "not_on_remote_branch" in str(bad5.get("invalid_reason"))

    # Good case (original pushed commit).
    good = finalize_evidence(
        dict(base, pgn=dict(base["pgn"])),
        repo=work,
        run_id=run_id,
        branch_commit_sha=commit,
    )
    assert good["pgn"]["evidence_status"] == EVIDENCE_STATUS_FINALIZED
    assert good["usable"] is True


def test_commit_evidence_script_run_id_escape_and_push(
    tmp_path: pathlib.Path,
) -> None:
    """F4/F5: path-escape refused; push to hard-coded ref; idempotent; diverge fails."""
    import json
    import subprocess

    script = ROOT / "tools/benchmark/scripts/commit_evidence_to_branch.sh"
    work, bare = _init_tmp_evidence_repos(tmp_path)
    zst = tmp_path / "a.pgn.zst"
    zst.write_bytes(b"script-payload\n")

    # Path escape / bad run_id.
    bad = subprocess.run(
        ["bash", str(script), "../evil", str(zst)],
        cwd=str(work),
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode != 0
    bad_j = json.loads(bad.stdout.strip().splitlines()[-1])
    assert bad_j["ok"] is False
    assert "invalid run_id" in bad_j["error"]

    dot = subprocess.run(
        ["bash", str(script), "..", str(zst)],
        cwd=str(work),
        capture_output=True,
        text=True,
        check=False,
    )
    assert dot.returncode != 0
    assert json.loads(dot.stdout.strip().splitlines()[-1])["ok"] is False

    # Good push to bare origin (not the real github origin).
    ok = subprocess.run(
        ["bash", str(script), "scr_ok", str(zst)],
        cwd=str(work),
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok.returncode == 0, ok.stdout + ok.stderr
    ok_j = json.loads(ok.stdout.strip().splitlines()[-1])
    assert ok_j["ok"] is True
    assert ok_j["branch_commit_sha"]
    # Confirm only evidence ref updated on bare.
    refs = subprocess.check_output(
        ["git", "--git-dir", str(bare), "show-ref"], text=True
    )
    assert "refs/heads/bench/evidence" in refs

    # Idempotent identical re-run.
    ok2 = subprocess.run(
        ["bash", str(script), "scr_ok", str(zst)],
        cwd=str(work),
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok2.returncode == 0, ok2.stdout + ok2.stderr
    assert json.loads(ok2.stdout.strip().splitlines()[-1])["ok"] is True

    # Different content for same run_id → refuse.
    zst2 = tmp_path / "b.pgn.zst"
    zst2.write_bytes(b"different\n")
    clash = subprocess.run(
        ["bash", str(script), "scr_ok", str(zst2)],
        cwd=str(work),
        capture_output=True,
        text=True,
        check=False,
    )
    assert clash.returncode != 0
    assert "different content" in json.loads(
        clash.stdout.strip().splitlines()[-1]
    )["error"]


def test_m3_env_bypass_ignored_in_process(tmp_path: pathlib.Path, monkeypatch) -> None:
    """M3: NABLA_PGN_STORE_ROOT_TEST is ignored; missing mount preflight message.

    DEFAULT points at a missing mount. An env var naming a *writable* tmp mount
    must not rescue preflight — production must not read that env var.
    """
    import harness.match as match_mod
    from harness.match import ensure_pgn_export_ready

    missing = tmp_path / "missing_mount_for_m3"
    bypass = tmp_path / "env_bypass_mount"
    bypass.mkdir()
    (bypass / "nabla" / "pgn").mkdir(parents=True)
    monkeypatch.setattr(match_mod, "_STORE_ROOT_OVERRIDE", None)
    monkeypatch.setattr(
        match_mod, "DEFAULT_PGN_EXPORT_DIR", missing / "nabla" / "pgn"
    )
    monkeypatch.setenv("NABLA_PGN_STORE_ROOT_TEST", str(bypass))
    try:
        ensure_pgn_export_ready(registered=True)
        raise AssertionError("expected missing mount refuse")
    except RuntimeError as exc:
        msg = str(exc).lower()
        assert "registered store mount missing" in msg, str(exc)


def test_m3_no_production_read_of_store_env_var() -> None:
    """M3: production sources must not read NABLA_PGN_STORE_ROOT_TEST."""
    import re

    root = ROOT / "tools" / "benchmark"
    banned = re.compile(r"NABLA_PGN_STORE_ROOT_TEST")
    offenders: list[str] = []
    for path in root.rglob("*.py"):
        rel = str(path.relative_to(root))
        if rel.startswith("tests/") or "/tests/" in rel:
            continue
        text = path.read_text(encoding="utf-8")
        if banned.search(text):
            offenders.append(rel)
    assert offenders == [], f"production reads store env var: {offenders}"


def test_session_real_store_touch_count_zero() -> None:
    """PL §3: no test may have touched the real registered store (count == 0)."""
    cf = sys.modules.get("conftest") or sys.modules.get("tests.conftest")
    assert cf is not None
    assert len(cf._SESSION_VIOLATIONS) == 0


def test_mb_audit_hook_catches_guarded_fake_touch(tmp_path: pathlib.Path) -> None:
    """M-b: subprocess probe against a retargeted fake guard prefix fails."""
    import subprocess

    fake_root = tmp_path / "fake_audit_guard"
    fake_root.mkdir()
    guard = str(fake_root.resolve())
    tests_dir = ROOT / "tools" / "benchmark" / "tests"
    probe = tests_dir / "_tmp_audit_probe.py"
    probe.write_text(
        f'''
import os

FAKE = {guard!r}

def test_probe_stat_open_listdir_fake_guard():
    os.stat(FAKE)
    os.listdir(FAKE)
    open(os.path.join(FAKE, "probe.txt"), "w").close()
''',
        encoding="utf-8",
    )
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT / "tools" / "benchmark"),
        "NABLA_TEST_GUARD_PREFIX": guard,
    }
    try:
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                str(probe),
                "-p",
                "no:cacheprovider",
                "-q",
                "--tb=line",
            ],
            cwd=str(ROOT / "tools" / "benchmark"),
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
    finally:
        probe.unlink(missing_ok=True)
    combined = (proc.stdout or "") + (proc.stderr or "")
    assert proc.returncode != 0, combined
    assert (
        "session store guard" in combined.lower()
        or "registered path" in combined.lower()
        or "audit:" in combined.lower()
        or "guard:" in combined.lower()
    ), combined


def test_recommend_rounds_nan_inf_fail_closed() -> None:
    """NaN/inf σ raise ValueError (no accidental int/Overflow traceback)."""
    from harness.recompute_h5_p90 import recommend_rounds

    for bad in (float("nan"), float("inf"), float("-inf")):
        try:
            recommend_rounds(bad)
            raise AssertionError(f"expected ValueError for {bad!r}")
        except ValueError as exc:
            assert "finite" in str(exc).lower() or "sigma" in str(exc).lower()


def test_recompute_from_json_refuses_tracked_and_invalid() -> None:
    """N-R: module --from-json rejects tracked stand-in / INVALID / superseded."""
    import tempfile

    from harness.recompute_h5_p90 import load_sigma_from_json
    import harness.config as cfg

    tracked = ROOT / "benchmarks" / "harness" / "sigma_pg_L0.json"
    if tracked.is_file():
        try:
            load_sigma_from_json(tracked)
            raise AssertionError("expected refuse tracked stand-in")
        except SystemExit as exc:
            assert "tracked" in str(exc).lower() or "stand" in str(exc).lower() or "canonical" in str(exc).lower() or "parent" in str(exc).lower()

    with tempfile.TemporaryDirectory() as td:
        run_dir = pathlib.Path(td) / "runs"
        run_dir.mkdir()
        old = cfg.RUN_DIR
        cfg.RUN_DIR = run_dir
        try:
            inv = run_dir / "sigma_pg_L1.json"
            inv.write_text(json.dumps({"usable": False, "invalid": True, "sigma_pg": 0.5}), encoding="utf-8")
            try:
                load_sigma_from_json(inv)
                raise AssertionError("expected refuse usable!=true")
            except SystemExit as exc:
                assert "usable" in str(exc).lower()
            bad = run_dir / "sigma_pg_L1.superseded-x.json"
            bad.write_text("{}", encoding="utf-8")
            try:
                load_sigma_from_json(bad)
                raise AssertionError("expected refuse superseded")
            except SystemExit as exc:
                assert "superseded" in str(exc).lower()
        finally:
            cfg.RUN_DIR = old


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
    """Delegate to pytest so conftest store isolation and summary lines apply."""
    import pytest as _pytest

    raise SystemExit(
        _pytest.main(
            [str(pathlib.Path(__file__).resolve()), "-v", "--tb=line"]
        )
    )


if __name__ == "__main__":
    main()
