"""Structural search gate (S2) — replaces ±% node envelopes.

Rules (fail the run on any breach):

1. **Binary identity.** Candidate and baseline share the same engine binary
   SHA256. Only ``Param_*`` UCI options may differ; any other option drift fails.
2. **Seldepth caps** from ``crates/nabla-core/src/select.rs``:
   - Level 0: max ply 2 — root calls ``field_leaf(child, 1, true)``; check
     extension explores at most one further ply with ``extend_checks=false``
     (``field_leaf``, lines ~221–248; root dispatch ~449).
   - Level 1: max ply ``Q_HARD_PLY`` = 32 — ``qsearch`` stops at
     ``ply >= Q_HARD_PLY`` (constants lines 14–17; stop test line ~257).
   - Level 2: max ply ``Q_HARD_PLY`` = 32 — ``reply_node`` at ply 1 then
     ``qsearch`` from ply 2 up to the same hard cap (``reply_node`` ~300–316).
3. **Zero budget exhaustion.** No move may report ``budget_exhausted``.

Nodes / evaluations / seldepth are still logged for information.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

# Mirrored from crates/nabla-core/src/select.rs (do not invent new caps).
Q_MAX_PLY = 16  # select.rs L15 — capture qsearch soft cap
Q_HARD_PLY = 32  # select.rs L17 — hard cap incl. check evasions

# Structural seldepth maxima per Level (see module docstring for citations).
SELDEPTH_LIMIT: dict[int, int] = {
    0: 2,
    1: Q_HARD_PLY,
    2: Q_HARD_PLY,
}

SELDEPTH_CITATIONS = {
    0: "crates/nabla-core/src/select.rs field_leaf (~L221–248) + decide root L449",
    1: "crates/nabla-core/src/select.rs Q_HARD_PLY L17; qsearch stop L257",
    2: "crates/nabla-core/src/select.rs reply_node ~L300–316; Q_HARD_PLY L17",
}


@dataclass
class MoveRecord:
    level: int
    param_hash: str
    nodes: int
    evaluations: int
    seldepth: int
    budget_exhausted: bool = False
    engine: str | None = None


@dataclass
class StructuralGateResult:
    passed: bool
    failures: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def option_diff_allowed(
    baseline_options: dict[str, Any],
    candidate_options: dict[str, Any],
) -> list[str]:
    """Return failure strings if non-Param_* options differ."""
    failures: list[str] = []
    keys = set(baseline_options) | set(candidate_options)
    for k in sorted(keys):
        b = baseline_options.get(k)
        c = candidate_options.get(k)
        if b == c:
            continue
        if k.startswith("Param_") or k.startswith("param_"):
            continue
        failures.append(f"option {k!r} differs: baseline={b!r} candidate={c!r}")
    return failures


def check_structural(
    records: list[MoveRecord],
    *,
    expected_level: int,
    expected_param_hash: str,
    baseline_binary_sha256: str,
    candidate_binary_sha256: str,
    baseline_options: dict[str, Any],
    candidate_options: dict[str, Any],
    allowed_param_hashes: set[str] | None = None,
) -> StructuralGateResult:
    failures: list[str] = []
    details: dict[str, Any] = {
        "seldepth_limit": SELDEPTH_LIMIT.get(expected_level),
        "seldepth_citation": SELDEPTH_CITATIONS.get(expected_level),
        "n_moves": len(records),
    }

    if baseline_binary_sha256 != candidate_binary_sha256:
        failures.append(
            f"binary hash mismatch: baseline={baseline_binary_sha256} "
            f"candidate={candidate_binary_sha256}"
        )
    failures.extend(option_diff_allowed(baseline_options, candidate_options))

    if not records:
        failures.append("no telemetry records")
        return StructuralGateResult(passed=False, failures=failures, details=details)

    bad_level = sum(1 for r in records if r.level != expected_level)
    # Level-2 clock may fall back to Level 1 below LOW_TIME_MS (uci main.rs).
    # With nodes=1e9 primary track, remaining clock should stay above 100 ms;
    # any L2→L1 fallback still fails the gate (N-B).
    l2_fallback = 0
    if expected_level == 2:
        l2_fallback = sum(1 for r in records if r.level == 1)
        bad_level = sum(1 for r in records if r.level not in (2, 1))
        if l2_fallback:
            failures.append(
                f"L2→L1 low-time fallback on {l2_fallback} moves "
                "(forbidden on primary track with nodes=1e9)"
            )
    if bad_level:
        failures.append(f"unexpected Level on {bad_level} moves (expected {expected_level})")
    details["l2_low_time_fallback_moves"] = l2_fallback

    allowed = allowed_param_hashes or {expected_param_hash}
    bad_hash = sum(1 for r in records if r.param_hash not in allowed)
    if bad_hash:
        failures.append(
            f"param_hash mismatch on {bad_hash} moves (allowed {sorted(allowed)})"
        )

    lim = SELDEPTH_LIMIT[expected_level]
    over_ply = [r for r in records if r.level == expected_level and r.seldepth > lim]
    if over_ply:
        mx = max(r.seldepth for r in over_ply)
        failures.append(
            f"seldepth {mx} exceeds Level {expected_level} structural limit {lim} "
            f"({SELDEPTH_CITATIONS[expected_level]}) on {len(over_ply)} moves"
        )
    details["max_seldepth_observed"] = max(r.seldepth for r in records)

    exhausted = sum(1 for r in records if r.budget_exhausted)
    details["budget_exhausted_moves"] = exhausted
    if exhausted:
        failures.append(f"budget_exhausted on {exhausted} moves (primary track requires zero)")

    # Informational aggregates (not pass/fail).
    nodes = [r.nodes for r in records]
    evals = [r.evaluations for r in records]
    details["info"] = {
        "mean_nodes": sum(nodes) / len(nodes),
        "max_nodes": max(nodes),
        "mean_evaluations": sum(evals) / len(evals),
    }

    return StructuralGateResult(passed=not failures, failures=failures, details=details)
