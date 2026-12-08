"""Pre-registered SPRT / truncation / multiplicity (committed BEFORE games).

Machine-readable twin of ``docs/research/harness-registration.md``.
H5 refuses to start until ``h5_build.json`` placeholders are filled.
"""

from __future__ import annotations

import json
import pathlib
from dataclasses import asdict, dataclass
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[3]
H5_BUILD_PATH = ROOT / "tools" / "benchmark" / "harness" / "h5_build.json"
REGISTRATION_DOC = ROOT / "docs" / "research" / "harness-registration.md"

# ---------------------------------------------------------------------------
# Multiplicity (Bonferroni for sequential/TOST only — protocol L151–153)
# ---------------------------------------------------------------------------

# Confirmatory hypotheses. H1/H4/H6/H9 are fixed-n 95% CI tests (outside the
# sequential Bonferroni α). Sequential/TOST SPRTs: H2, H3, H5, H7.
SEQUENTIAL_TOST_FAMILY = ("H2", "H3", "H5", "H7")
# H2 is run at Levels 0 and 1; counted as ONE intersection test (accept only if
# both Levels accept H1). Family size for α = 4 sequential/TOST slots.
SEQUENTIAL_FAMILY_SIZE = 4  # H2(intersection), H3, H5, H7
# Alternative documented but NOT used: FAMILY_SIZE_WITH_H2_SPLIT = 5 → α=0.01
FAMILY_ALPHA = 0.05
CONFIRMATORY_SPRT_ALPHA = FAMILY_ALPHA / SEQUENTIAL_FAMILY_SIZE  # 0.0125
# Protocol text still cites 0.05/8 = 0.00625 for H5 as registered L140–144.
# H5 runs at the REGISTERED protocol α=0.00625 (not the re-scoped 0.0125).
H5_PROTOCOL_ALPHA = 0.05 / 8  # 0.00625 — as registered, unchanged
CONFIRMATORY_BETA = 0.05

FIXED_N_CI_HYPOTHESES = ("H1", "H4", "H6", "H9")  # 95% CI; not α=0.00625 Bonferroni


@dataclass(frozen=True)
class H5Registration:
    """Single confirmatory H5 build. Placeholders must be non-empty before games."""

    commit: str  # full git SHA of the tuned build
    param_hash: str  # Params::hash_hex of tuned.uci / installed defaults
    tuned_uci_path: str  # path to tuned options file once handed over
    notes: str


def load_h5_build() -> dict[str, Any]:
    if not H5_BUILD_PATH.exists():
        raise FileNotFoundError(f"missing {H5_BUILD_PATH}")
    return json.loads(H5_BUILD_PATH.read_text(encoding="utf-8"))


def h5_build_ready(data: dict[str, Any] | None = None) -> tuple[bool, str]:
    d = data if data is not None else load_h5_build()
    commit = (d.get("commit") or "").strip()
    ph = (d.get("param_hash") or "").strip()
    if not commit or commit.upper() == "PLACEHOLDER":
        return False, "H5 commit placeholder empty — fill tools/benchmark/harness/h5_build.json"
    if not ph or ph.upper() == "PLACEHOLDER":
        return False, "H5 param_hash placeholder empty — fill tools/benchmark/harness/h5_build.json"
    return True, "ok"


def require_h5_ready() -> dict[str, Any]:
    d = load_h5_build()
    ok, msg = h5_build_ready(d)
    if not ok:
        raise RuntimeError(msg)
    return d


# ---------------------------------------------------------------------------
# H5 confirmatory SPRT (protocol L140–144 + Evaluator N-C)
# ---------------------------------------------------------------------------

H5_SPRT = {
    "label": "confirmatory",
    "hypothesis": "H5",
    "protocol_ref": "docs/research/hypotheses-and-protocol.md L140-144",
    "elo_model": "logistic",
    "elo0": 0.0,
    "elo1": 10.0,
    "alpha": H5_PROTOCOL_ALPHA,  # 0.00625
    "beta": CONFIRMATORY_BETA,  # 0.05
    "level": 1,
    "temperature": 0,
    "track": "primary_tc_nodes",
    "tc": "10+0.1",
    "nodes": 1_000_000_000,
    "rounds": 20_000,  # N-C: pre-registered truncation
    "games_per_round": 2,
    "max_games": 40_000,
    "opening_order": "sequential",  # N-D: refuse random
    "book": "8moves_v3.pgn.shuf",  # produced by seeded shuffle
    "decision_authority": "H5",  # N-A: merge/ship follows H5 only
    "power_note": (
        "At true +10 logistic Elo, power ≈0.95–0.97 with 20k rounds; "
        "at true +5, accept-H1 rate only ≈37–42% (Evaluator mc2.py). "
        "A smaller real gain must not be read as 'failed tuning'."
    ),
    "truncation": {
        "rounds": 20_000,
        "games": 40_000,
        "fallback": "fixed_n_ci_98_75",
        "fallback_detail": (
            "If SPRT undecided at 20,000 rounds: compute the 98.75% two-sided "
            "logistic-Elo CI from the pentanomial (keeps α=0.00625 TOST-compatible). "
            "Accept H1 iff CI lower bound > 0; accept H0 iff CI upper bound < 10; "
            "else inconclusive. Undecided rate at true +10 ≈ 0.25% (Evaluator mc2)."
        ),
        "expected_games_band": "8k–40k",  # N-F
        "undecided_at_20k_rounds_true_plus10": 0.0025,
        "power_at_true_plus10": "0.95–0.97",
        "power_at_true_plus5": "0.37–0.42",
    },
}

# Exploratory nElo [0,5] α=0.05 — information only; cannot override H5 (N-A).
EXPLORATORY_NELO = {
    "label": "exploratory",
    "elo_model": "normalized",
    "elo0": 0.0,
    "elo1": 5.0,
    "alpha": 0.05,
    "beta": 0.05,
    "decision_authority": "none_information_only",
    "note": "Must not govern merge/ship; H5 is authoritative.",
    # Dropped: exploratory at α=0.00625 (N-C) — would need two books.
}

# Primary track (N-B)
PRIMARY_TRACK = {
    "name": "primary_tc_nodes",
    "tc": "10+0.1",
    "nodes": 1_000_000_000,
    "adjudication": "none",
    "threads": 1,
    "hash_mb": 16,
    "budget_exhausted_required": 0,
    "replay_positions_min": 1000,
}

# Book shuffle (N-D)
BOOK_SHUFFLE = {
    "source": "8moves_v3.pgn",
    "seed": 20261208,
    "output": "8moves_v3.pgn.shuf",
    "order_on_confirmatory": "sequential",
    "refuse_order_random_on_confirmatory": True,
}


def registration_manifest() -> dict[str, Any]:
    h5 = load_h5_build() if H5_BUILD_PATH.exists() else {}
    ready, msg = h5_build_ready(h5) if h5 else (False, "no h5_build.json")
    return {
        "registered_at": "2026-12-08",
        "multiplicity": {
            "method": "Bonferroni (not Holm)",
            "sequential_tost_family": list(SEQUENTIAL_TOST_FAMILY),
            "h2_rule": "intersection across Levels 0 and 1 (one family slot)",
            "sequential_family_size": SEQUENTIAL_FAMILY_SIZE,
            "family_alpha": FAMILY_ALPHA,
            "sprt_alpha_scoped": CONFIRMATORY_SPRT_ALPHA,
            "h5_protocol_alpha": H5_PROTOCOL_ALPHA,
            "fixed_n_ci_hypotheses": list(FIXED_N_CI_HYPOTHESES),
            "note": (
                "α=0.00625 applies to sequential/TOST designs as in protocol. "
                "H5 uses the registered 0.05/8. H1/H4/H6/H9 stay fixed-n 95% CI."
            ),
        },
        "h5": H5_SPRT,
        "h5_build": h5,
        "h5_build_ready": ready,
        "h5_build_status": msg,
        "exploratory_nelo": EXPLORATORY_NELO,
        "primary_track": PRIMARY_TRACK,
        "book_shuffle": BOOK_SHUFFLE,
        "decision_rule": (
            "Merge/ship follows H5 only. Exploratory gates are informational and "
            "cannot override H5."
        ),
    }
