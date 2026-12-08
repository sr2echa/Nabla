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
# Multiplicity
# ---------------------------------------------------------------------------

SEQUENTIAL_TOST_FAMILY = ("H2", "H3", "H5", "H7")
SEQUENTIAL_FAMILY_SIZE = 4
FAMILY_ALPHA = 0.05
CONFIRMATORY_SPRT_ALPHA = FAMILY_ALPHA / SEQUENTIAL_FAMILY_SIZE
H5_PROTOCOL_ALPHA = 0.05 / 8  # 0.00625
CONFIRMATORY_BETA = 0.05
FIXED_N_CI_HYPOTHESES = ("H1", "H4", "H6", "H9")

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
    d = data if data is not None else load_h5_build()
    if d.get("f1_or_tsat_trip_blocks_h5"):
        return False, (
            "H5 blocked: an F1/T-sat trip occurred in a candidate fit — "
            "Project Lead must name a build by amendment"
        )
    commit = (d.get("commit") or "").strip()
    ph = (d.get("param_hash") or "").strip()
    if not commit or commit.upper() == "PLACEHOLDER":
        return False, "H5 commit placeholder empty — fill tools/benchmark/harness/h5_build.json"
    if not ph or ph.upper() == "PLACEHOLDER":
        return False, "H5 param_hash placeholder empty — fill tools/benchmark/harness/h5_build.json"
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

H5_SPRT = {
    "label": "confirmatory",
    "hypothesis": "H5",
    "amendment": AMENDMENT_A1,
    "protocol_ref": "docs/research/hypotheses-and-protocol.md L140-144",
    "elo_model": "logistic",
    "elo0": 0.0,
    "elo1": 10.0,
    "alpha": H5_PROTOCOL_ALPHA,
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
    "post_run_validator": {
        "time_forfeit": "any => run invalid",
        "l2_to_l1_demotion": "any => run invalid",
        "on_invalid": (
            "exit non-zero; report count + opening indices; for confirmatory "
            "rerun from opening 1 nodes-only (no tc)"
        ),
    },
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


def registration_manifest() -> dict[str, Any]:
    h5 = load_h5_build() if H5_BUILD_PATH.exists() else {}
    ready, msg = h5_build_ready(h5) if h5 else (False, "no h5_build.json")
    k = int(h5.get("game_screened_builds_k") or 1) if h5 else 1
    return {
        "registered_at": "2026-12-08",
        "amendment_a1": AMENDMENT_A1,
        "multiplicity": {
            "method": "Bonferroni (not Holm)",
            "sequential_tost_family": list(SEQUENTIAL_TOST_FAMILY),
            "h2_rule": "intersection across Levels 0 and 1",
            "sequential_family_size": SEQUENTIAL_FAMILY_SIZE,
            "h5_protocol_alpha": H5_PROTOCOL_ALPHA,
            "h5_alpha_effective": confirmatory_alpha(H5_PROTOCOL_ALPHA, k),
            "game_screened_builds_k": k,
            "fixed_n_ci_hypotheses": list(FIXED_N_CI_HYPOTHESES),
        },
        "h5": H5_SPRT,
        "h5_build": h5,
        "h5_build_ready": ready,
        "h5_build_status": msg,
        "exploratory_nelo": EXPLORATORY_NELO,
        "primary_track": PRIMARY_TRACK,
        "book_partition": BOOK_PARTITION,
        "ava_prime_diagnostic": AVA_PRIME_DIAGNOSTIC,
        "decision_rule": (
            "Merge/ship follows H5 only. Cap undecided → INCONCLUSIVE "
            "(98.75% CI informational). Exploratory and A′ are diagnostic."
        ),
    }
