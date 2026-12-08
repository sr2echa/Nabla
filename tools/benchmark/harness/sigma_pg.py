"""Measure per-game σ (sigma_pg) at Temperature=0 from ≥500 pairs (N-E)."""

from __future__ import annotations

import math
from typing import Sequence


VALS = (0.0, 0.25, 0.5, 0.75, 1.0)


def sigma_pg_from_ptnml(ptnml: Sequence[int]) -> dict:
    """Fishtest-style per-game σ from pentanomial pair frequencies.

    σ_pg = √(2 · Var(pair_score)) where pair_score ∈ {0,0.25,0.5,0.75,1}.
    """
    n = sum(ptnml)
    if n < 1:
        raise ValueError("empty pentanomial")
    probs = [c / n for c in ptnml]
    mu = sum(p * v for p, v in zip(probs, VALS))
    var = sum(p * (v - mu) ** 2 for p, v in zip(probs, VALS))
    sigma_pg = math.sqrt(2.0 * var)
    return {
        "pairs": n,
        "games": 2 * n,
        "ptnml": list(ptnml),
        "mean_pair_score": mu,
        "var_pair": var,
        "sigma_pg": sigma_pg,
        "drawishness_note": "Measure at Temperature=0; Exp0 T=30 σ_pg must not be reused for judging budgets.",
    }


def require_min_pairs(ptnml: Sequence[int], min_pairs: int = 500) -> None:
    if sum(ptnml) < min_pairs:
        raise RuntimeError(f"need ≥{min_pairs} pairs for σ_pg; got {sum(ptnml)}")


def sigma_spread_ok(ptnml: Sequence[int], *, sigma_pg: float | None = None) -> tuple[bool, str]:
    """Usable σ requires σ_pg > 0 and ≥2 occupied pentanomial bins."""
    occupied = sum(1 for c in ptnml if c > 0)
    if sigma_pg is None:
        sigma_pg = float(sigma_pg_from_ptnml(ptnml)["sigma_pg"])
    if sigma_pg <= 0 or occupied < 2:
        return (
            False,
            f"sigma_pg spread insufficient: sigma_pg={sigma_pg}, "
            f"occupied_ptnml_bins={occupied} (need sigma_pg>0 and ≥2 occupied bins)",
        )
    return True, ""
