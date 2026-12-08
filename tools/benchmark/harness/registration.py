"""Pre-registered SPRT / truncation / multiplicity (committed BEFORE games).

Amendment A1 / audit v3.3. Twin of ``docs/research/harness-registration.md``.
"""

from __future__ import annotations

import json
import pathlib
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[3]
H5_BUILD_PATH = ROOT / "tools" / "benchmark" / "harness" / "h5_build.json"

AMENDMENT_A1 = {
    "id": "A1",
    "dated": "2026-12-08 08:45 IST",
    "audit": "v3.3",
    "refinements": ["A1.4", "A1.7"],
    "rev": "A1-rev1",
    "clock_ruling": "confirmatory_and_sigma_nodes_only_no_tc",
}

# ---------------------------------------------------------------------------
# Multiplicity (A1-rev1 A1.6)
# ---------------------------------------------------------------------------
# Bonferroni over the 8-hypothesis confirmatory family (H1–H7, H9).
# Each sequential/TOST test uses α_i = 0.05/8. H2 is one intersection test
# across Levels 0 and 1 (not two family slots). A-vs-A′ is diagnostic and
# outside the family. If k>1 builds are game-screened, α_i := α_i / k.

CONFIRMATORY_FAMILY = ("H1", "H2", "H3", "H4", "H5", "H6", "H7", "H9")
CONFIRMATORY_FAMILY_SIZE = 8
FAMILYWISE_ALPHA = 0.05
ALPHA_I = FAMILYWISE_ALPHA / CONFIRMATORY_FAMILY_SIZE  # 0.00625
CONFIRMATORY_BETA = 0.05
SEQUENTIAL_TOST_FAMILY = ("H2", "H3", "H5", "H7")  # each uses ALPHA_I
FIXED_N_CI_HYPOTHESES = ("H1", "H4", "H6", "H9")
# Back-compat alias used by older call sites / docs references.
H5_PROTOCOL_ALPHA = ALPHA_I

# Clock-only soft budget at 10+0.1 (integer division): 27_160 nodes.
CLOCK_ONLY_L2_NODE_CAP_AT_10_PLUS_0_1 = 27_160

# ---------------------------------------------------------------------------
# Books (audit v3.3)
# ---------------------------------------------------------------------------

BOOK_8MOVES_SHA256 = "5835239f88cc2c7511b177c32392a69f3ede21819cf0616f80a7f907cd21d17e"
BOOK_NOOB_SHA256 = "2011193b4854e9a8cfdc05312ca2dbaffa6ceae3abbdee20e2ead2a18a603347"
BOOK_8MOVES_N = 34_700
BOOK_NOOB_N = 150_932
BOOK_8MOVES_SHUFFLE_SEED = 20261208
BOOK_NOOB_SHUFFLE_SEED = 20261208
# Once-shuffled digests (locked in book_shuffle.lock.json; do not commit .shuf).
BOOK_8MOVES_SHUF_SHA256 = "0a6876c64275bb3127ca5880e357c9cdaca32bfccb8b22ce2c688d0117ac2115"
BOOK_NOOB_SHUF_SHA256 = "f3194cdd0521a900a7af68a83d82b6c14cd46ce603e1f202dfe038f6eea14ab8"

# Slices (1-based, order=sequential). fastchess 1.8.3 start= is 1-based.
FASTCHESS_START_INDEXING = "1-based"
H5_MAX_ROUNDS = 34_200
SIGMA_START = 34_201
SIGMA_ROUNDS = 500
AVA_PRIME_START = 1
AVA_PRIME_MAX_ROUNDS = 20_000
EXPLORATORY_NELO_START = 20_001
EXPLORATORY_NELO_ROUNDS = 28_000

BOOK_PARTITION = {
    "fastchess_start_indexing": FASTCHESS_START_INDEXING,
    "fastchess_start_doc": (
        "fastchess alpha 1.8.3: start=(1|N), default 1. Verified start=0 → "
        "'Starting offset must be at least 1!'; start=1/2/3 select 1st/2nd/3rd."
    ),
    "no_wrap_rule": "assert start + rounds - 1 <= slice_end (and <= book size)",
    "never_edit_shuffled_files": True,
    "8moves_v3": {
        "source": "8moves_v3.pgn",
        "source_sha256": BOOK_8MOVES_SHA256,
        "source_url": "official-stockfish/books",
        "n": BOOK_8MOVES_N,
        "shuffle_seed": BOOK_8MOVES_SHUFFLE_SEED,
        "shuffled": "8moves_v3.pgn.shuf",
        "shuffled_sha256": BOOK_8MOVES_SHUF_SHA256,
        "h5": {
            "order": "sequential",
            "start": 1,
            "rounds_max": H5_MAX_ROUNDS,
            "refuse_above_message": (
                "H5 rounds N>34200 refused: stop and report to Project Lead "
                "(openings 34201–34700 reserved for σ_pg)."
            ),
        },
        "sigma_pg": {
            "order": "sequential",
            "start": SIGMA_START,
            "rounds": SIGMA_ROUNDS,
            "slice_end": BOOK_8MOVES_N,
        },
    },
    "noob_3moves": {
        "source": "noob_3moves.epd",
        "source_zip": "noob_3moves.epd.zip",
        "source_sha256": BOOK_NOOB_SHA256,
        "source_url": "official-stockfish/books",
        "n": BOOK_NOOB_N,
        "shuffle_seed": BOOK_NOOB_SHUFFLE_SEED,
        "shuffled": "noob_3moves.epd.shuf",
        "shuffled_sha256": BOOK_NOOB_SHUF_SHA256,
        "ava_prime": {
            "order": "sequential",
            "start": AVA_PRIME_START,
            "rounds_max": AVA_PRIME_MAX_ROUNDS,
            "slice_end": AVA_PRIME_MAX_ROUNDS,
        },
        "exploratory_nelo": {
            "order": "sequential",
            "start": EXPLORATORY_NELO_START,
            "rounds": EXPLORATORY_NELO_ROUNDS,
            "slice_end": EXPLORATORY_NELO_START + EXPLORATORY_NELO_ROUNDS - 1,  # 48000
        },
    },
}


def load_h5_build() -> dict[str, Any]:
    if not H5_BUILD_PATH.exists():
        raise FileNotFoundError(f"missing {H5_BUILD_PATH}")
    return json.loads(H5_BUILD_PATH.read_text(encoding="utf-8"))


def h5_build_ready(data: dict[str, Any] | None = None) -> tuple[bool, str]:
    """S-4: ``f1_or_tsat_trip_blocks_h5`` defaults True; block unless PL clearance."""
    d = data if data is not None else load_h5_build()
    blocks = d.get("f1_or_tsat_trip_blocks_h5")
    if blocks is None:
        blocks = True  # A1-rev1 / Evaluator S-4 default
    if blocks:
        clearance = (d.get("pl_clearance_amendment") or "").strip()
        if not clearance or clearance.upper() == "PLACEHOLDER":
            return False, (
                "H5 blocked: f1_or_tsat_trip_blocks_h5 (default true) — "
                "record pl_clearance_amendment naming the Project Lead clearance"
            )
    commit = (d.get("commit") or "").strip()
    ph = (d.get("param_hash") or "").strip()
    if not commit or commit.upper() == "PLACEHOLDER":
        return False, "H5 commit placeholder empty — fill tools/benchmark/harness/h5_build.json"
    if not ph or ph.upper() == "PLACEHOLDER":
        return False, "H5 param_hash placeholder empty — fill tools/benchmark/harness/h5_build.json"
    tuned = (d.get("tuned_uci_path") or "").strip()
    if not tuned or tuned.upper() == "PLACEHOLDER":
        return False, "H5 tuned_uci_path placeholder empty — required tuned build path"
    rule = (d.get("selection_rule") or "").strip()
    if not rule or rule.upper() == "PLACEHOLDER":
        return False, "H5 selection_rule empty"
    if d.get("selection_rule_declared_before_first_fit") is not True:
        return False, "selection_rule_declared_before_first_fit must be true"
    return True, "ok"


def require_h5_ready() -> dict[str, Any]:
    d = load_h5_build()
    ok, msg = h5_build_ready(d)
    if not ok:
        raise RuntimeError(msg)
    return d


def confirmatory_alpha(base_alpha: float, game_screened_builds_k: int) -> float:
    k = max(1, int(game_screened_builds_k))
    return base_alpha / k


H5_BUILD_SELECTION = {
    "candidates": "fit 1 at rho in {1e-4, 1e-3} (TUNING_PLAN v2.1 L133)",
    "deterministic": True,
    "seed": None,
    "rule": (
        "Compare fit-1 candidates rho=1e-4 vs 1e-3 on the FULL validation split "
        "in f64. Tie if |l(1e-4)-l(1e-3)|/l(1e-3) < 1e-3 → choose rho=1e-3; "
        "else choose the lower loss. Any T-a / T-b / T-c / T-sat trip in fit 1 "
        "(either rho) or fit 2 blocks H5 until Project Lead names a build by "
        "amendment; T-edge alone does not block."
    ),
    "validation": "full_split_f64",
    "tie_relative_tol": 1e-3,
    "tie_break": "rho=1e-3",
    "blocking_trips": ["T-a", "T-b", "T-c", "T-sat"],
    "non_blocking_trips": ["T-edge"],
    "declared_before_first_fit": True,
    "game_screened_builds_k_field": "game_screened_builds_k",
    "alpha_if_game_screened": "each confirmatory alpha_i := alpha_i / k",
}

_POST_RUN_VALIDATOR = {
    "time_forfeit": "any => run invalid",
    "l2_to_l1_demotion": "any => run invalid",
    "on_invalid": (
        "exit non-zero; report count + opening indices; for confirmatory "
        "rerun from opening 1 nodes-only (no tc)"
    ),
}

# A1.1 / A1.6: sequential SPRT / TOST share ALPHA_I.
H2_SPRT = {
    "label": "confirmatory",
    "hypothesis": "H2",
    "amendment": AMENDMENT_A1,
    "elo_model": "logistic",
    "elo0": 0.0,
    "elo1": 10.0,
    "alpha": ALPHA_I,
    "beta": CONFIRMATORY_BETA,
    "levels": (0, 1),
    "intersection": True,
    "note": "One intersection test across L0 and L1 (single family slot).",
    "temperature": 0,
    "track": "primary_nodes",
    "tc": None,
    "nodes": 1_000_000_000,
    "post_run_validator": _POST_RUN_VALIDATOR,
}

H3_SPRT = {
    "label": "confirmatory",
    "hypothesis": "H3",
    "amendment": AMENDMENT_A1,
    "elo_model": "logistic",
    "elo0": 0.0,
    "elo1": 10.0,
    "alpha": ALPHA_I,
    "beta": CONFIRMATORY_BETA,
    "level": 0,
    "temperature": 0,
    "track": "primary_nodes",
    "tc": None,
    "nodes": 1_000_000_000,
    "post_run_validator": _POST_RUN_VALIDATOR,
}

H5_SPRT = {
    "label": "confirmatory",
    "hypothesis": "H5",
    "amendment": AMENDMENT_A1,
    "protocol_ref": "docs/research/hypotheses-and-protocol.md L140-144",
    "a1_clause": "A1.1",
    "elo_model": "logistic",
    "elo0": 0.0,
    "elo1": 10.0,
    "alpha": ALPHA_I,
    "beta": CONFIRMATORY_BETA,
    "level": 1,
    "temperature": 0,
    "track": "primary_nodes",
    "tc": None,  # A1-rev1: confirmatory + sigma are nodes-only, no tc, period
    "nodes": 1_000_000_000,
    "rounds": 20_000,
    "games_per_round": 2,
    "max_games": 40_000,
    "opening_order": "sequential",
    "opening_start": 1,
    "opening_hard_cap": H5_MAX_ROUNDS,
    "book": "8moves_v3.pgn.shuf",
    "decision_authority": "H5",
    "build_selection": H5_BUILD_SELECTION,
    "truncation": {
        "rounds": 20_000,
        "games": 40_000,
        "at_cap": "INCONCLUSIVE",
        "ci_98_75": "information_only",
        "fallback_detail": (
            "If SPRT undecided at 20,000 rounds: INCONCLUSIVE. Report the "
            "98.75% logistic-Elo CI for information only — not a pass rule."
        ),
        "expected_games_band": "8k–40k",
    },
    "post_run_validator": _POST_RUN_VALIDATOR,
}

H7_TOST = {
    "label": "confirmatory",
    "hypothesis": "H7",
    "amendment": AMENDMENT_A1,
    "test": "TOST",
    "elo_model": "logistic",
    "margin_elo": 15.0,
    "alpha": ALPHA_I,
    "ci_level": 1.0 - 2.0 * ALPHA_I,  # 98.75%
    "temperature": 0,
    "track": "primary_nodes",
    "tc": None,
    "nodes": 1_000_000_000,
    "post_run_validator": _POST_RUN_VALIDATOR,
}

# Every sequential/TOST confirmatory test → ALPHA_I (then /k if screened).
CONFIRMATORY_SEQUENTIAL_TOST = {
    "H2": H2_SPRT,
    "H3": H3_SPRT,
    "H5": H5_SPRT,
    "H7": H7_TOST,
}

# A1.3: σ_pg measurement preconditions (PL-triggered; not auto-run).
SIGMA_PG = {
    "a1_clause": "A1.3",
    "min_pairs": 500,
    "temperature": 0,
    "book": "8moves_v3.pgn.shuf",
    "opening_start": SIGMA_START,
    "rounds": SIGMA_ROUNDS,
    "slice_end": BOOK_8MOVES_N,
    "excluded_from_h5_by_index": "openings 34201–34700",
    "h5_rounds_rule": (
        "A3.2: rounds=min(34200, max(20000, ceil(1.10·corrected_p90_rounds(σ)))); "
        "never lower. Stop and report to Project Lead if σ_pg≥0.65 or "
        f"corrected_p90_rounds>{H5_MAX_ROUNDS} (do not invade the σ_pg slice)."
    ),
}

EXPLORATORY_NELO = {
    "label": "exploratory",
    "elo_model": "normalized",
    "elo0": 0.0,
    "elo1": 5.0,
    "alpha": 0.05,
    "beta": 0.05,
    "book": "noob_3moves.epd.shuf",
    "opening_order": "sequential",
    "opening_start": EXPLORATORY_NELO_START,
    "rounds": EXPLORATORY_NELO_ROUNDS,
    "decision_authority": "none_information_only",
}

# Primary track for confirmatory + sigma: nodes-only (A1-rev1).
PRIMARY_TRACK = {
    "name": "primary_nodes",
    "tc": None,
    "nodes": 1_000_000_000,
    "adjudication": "none",
    "threads": 1,
    "hash_mb": 16,
    "budget_exhausted_required": 0,
    "replay_positions_min": 1000,
    "clock_only_l2_cap_at_10_plus_0_1": CLOCK_ONLY_L2_NODE_CAP_AT_10_PLUS_0_1,
}

AVA_PRIME_DIAGNOSTIC = {
    "label": "diagnostic_ava_prime",
    "family": "outside_confirmatory",
    "book": "noob_3moves.epd.shuf",
    "opening_start": AVA_PRIME_START,
    "rounds_max": AVA_PRIME_MAX_ROUNDS,
    "pass_criteria": {
        "min_occupied_ptnml_bins": 2,
        "sigma_pg_gt": 0.0,
        "llr_finite": True,
    },
    "identical_engine_expect": "all pairs in middle (1/2) pentanomial bin",
}

# V33-34: machine-readable SPRT stopped_reason schema (aggregation / consumers).
SPRT_STOPPED_REASONS = {
    "sprt_stop_conflict_error": "conflicting fastchess H0 and H1 stop lines",
    "sprt_llr_nonfinite_error": "NaN or ±inf LLR from fastchess or exact recompute",
    "sprt_delta_llr_error": (
        "ΔLLR between fastchess and exact harness LLR beyond SPRT_LLR_DISAGREE_TOL"
    ),
    "sprt_stop_vs_exact_error": (
        "fastchess SPRT stop disagrees with exact harness LLR vs bounds (check b)"
    ),
    "sprt_stop_at_cap_error": "fastchess SPRT stop line at or past the round cap",
    "sprt_continue_before_cap_error": "continue before the round cap with no stop",
    "truncate_inconclusive": "round cap reached; exact LLR inside bounds",
    "cap_exact_llr_accept_h0": "round cap; exact LLR at/below lower bound",
    "cap_exact_llr_accept_h1": "round cap; exact LLR at/above upper bound",
    "fastchess_sprt_accept_h0": "legacy alias; prefer sprt_accept_h0",
    "fastchess_sprt_accept_h1": "legacy alias; prefer sprt_accept_h1",
    "sprt_accept_h0": (
        "fastchess H0 stop line present and exact harness LLR not more than "
        "SPRT_LLR_DISAGREE_TOL (0.0056) inside the lower bound"
    ),
    "sprt_accept_h1": (
        "fastchess H1 stop line present and exact harness LLR not more than "
        "SPRT_LLR_DISAGREE_TOL (0.0056) inside the upper bound"
    ),
    "sprt_continue": "LLR still in-band (label only; never a silent accept)",
    "sigma_measurement_exempt_from_sprt_gate": (
        "σ_pg spread run; SPRT gate exempt for non-finite LLR with elo±1000 "
        "and confirmatory=False. Exact LLR at elo ±1000 is always NaN, so "
        "σ-shaped runs always take this exemption (acceptable for σ only; "
        "H5 refuses the sigma_pg label)"
    ),
    "zst_verify_failed": "PGN/log/moves zst failed decompress/length/sha256 verify",
    "pgn_missing": "required PGN absent for post-run forfeit scan",
    "pgn_game_count_mismatch": "PGN game count does not match gsprt.games",
    "pgn_export_missing": "registered run finished without a PGN export path",
    "export_refused_nonreal_run": (
        "inject/stand-in/empty/zero-game run refused for registered-store export"
    ),
}


def registration_manifest() -> dict[str, Any]:
    h5 = load_h5_build() if H5_BUILD_PATH.exists() else {}
    ready, msg = h5_build_ready(h5) if h5 else (False, "no h5_build.json")
    k = int(h5.get("game_screened_builds_k") or 1) if h5 else 1
    return {
        "registered_at": "2026-12-08",
        "amendment_a1": AMENDMENT_A1,
        "multiplicity": {
            "a1_clause": "A1.6",
            "method": "Bonferroni over 8-hypothesis family (not Holm; not /4)",
            "confirmatory_family": list(CONFIRMATORY_FAMILY),
            "confirmatory_family_size": CONFIRMATORY_FAMILY_SIZE,
            "familywise_alpha": FAMILYWISE_ALPHA,
            "alpha_i": ALPHA_I,
            "sequential_tost_family": list(SEQUENTIAL_TOST_FAMILY),
            "h2_rule": "one intersection test across Levels 0 and 1",
            "ava_prime": "diagnostic outside confirmatory family",
            "h5_alpha_effective": confirmatory_alpha(ALPHA_I, k),
            "game_screened_builds_k": k,
            "fixed_n_ci_hypotheses": list(FIXED_N_CI_HYPOTHESES),
        },
        "h2": H2_SPRT,
        "h3": H3_SPRT,
        "h5": H5_SPRT,
        "h7": H7_TOST,
        "sigma_pg": SIGMA_PG,
        "h5_build": h5,
        "h5_build_ready": ready,
        "h5_build_status": msg,
        "exploratory_nelo": EXPLORATORY_NELO,
        "primary_track": PRIMARY_TRACK,
        "book_partition": BOOK_PARTITION,
        "ava_prime_diagnostic": AVA_PRIME_DIAGNOSTIC,
        "sprt_stopped_reasons": dict(SPRT_STOPPED_REASONS),
        "decision_rule": (
            "Merge/ship follows H5 only. Cap undecided → INCONCLUSIVE "
            "(98.75% CI informational). Exploratory and A′ are diagnostic."
        ),
    }
