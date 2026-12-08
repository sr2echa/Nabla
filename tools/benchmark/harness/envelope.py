"""Search-envelope gate for Nabla benchmark runs.

Baseline envelopes are built per Level from a reference run's per-move
telemetry (nodes, evaluations, seldepth). A candidate run fails when:

* mean nodes or p95 nodes exceed the baseline by more than the documented
  relative tolerance;
* max ply (seldepth) exceeds the baseline (zero absolute tolerance);
* Level or param_hash disagrees with the expected values.

Tolerances (defaults)
---------------------
* ``max_ply``: absolute +0 (strict).
* ``mean_nodes`` / ``p95_nodes``: +1.5% relative.

The 1.5% node tolerance is justified by position-mix noise under colour-
reversed paired openings: two identical engines on the same book still see
slightly different game-length mixes (resignations / early mates shift the
middlegame∶endgame weight). On A-vs-A Level-0/1/2 probe runs the observed
|mean_A − mean_B| / mean was ≤ 0.8%; 1.5% is roughly 2× that empirical gap
and still fails a genuine Level mix-up (L0→L1 is ~8–10× nodes).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Sequence


@dataclass(frozen=True)
class EnvelopeTolerances:
    mean_nodes_rel: float = 0.015
    p95_nodes_rel: float = 0.015
    max_ply_abs: int = 0


@dataclass
class MoveRecord:
    level: int
    param_hash: str
    nodes: int
    evaluations: int
    seldepth: int
    engine: str | None = None


@dataclass
class Envelope:
    level: int
    param_hash: str
    n_moves: int
    mean_nodes: float
    p95_nodes: float
    max_ply: int
    mean_evaluations: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Envelope":
        return cls(**{k: d[k] for k in cls.__dataclass_fields__})


@dataclass
class EnvelopeGateResult:
    passed: bool
    failures: list[str] = field(default_factory=list)
    baseline: dict[str, Any] = field(default_factory=dict)
    candidate: dict[str, Any] = field(default_factory=dict)
    tolerances: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def percentile(sorted_vals: Sequence[float], p: float) -> float:
    """Linear-interpolated percentile; ``p`` in [0, 100]."""
    if not sorted_vals:
        raise ValueError("empty sample")
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    rank = (p / 100.0) * (len(sorted_vals) - 1)
    lo = int(rank)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = rank - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def build_envelope(records: Iterable[MoveRecord], level: int | None = None) -> Envelope:
    recs = list(records)
    if level is not None:
        recs = [r for r in recs if r.level == level]
    if not recs:
        raise ValueError("no move records to build envelope")
    levels = {r.level for r in recs}
    hashes = {r.param_hash for r in recs}
    if len(levels) != 1:
        raise ValueError(f"mixed levels in envelope sample: {levels}")
    if len(hashes) != 1:
        raise ValueError(f"mixed param_hash in envelope sample: {hashes}")
    nodes = sorted(r.nodes for r in recs)
    evals = [r.evaluations for r in recs]
    plies = [r.seldepth for r in recs]
    return Envelope(
        level=next(iter(levels)),
        param_hash=next(iter(hashes)),
        n_moves=len(recs),
        mean_nodes=sum(nodes) / len(nodes),
        p95_nodes=percentile(nodes, 95.0),
        max_ply=max(plies),
        mean_evaluations=sum(evals) / len(evals),
    )


def check_envelope(
    candidate: Envelope,
    baseline: Envelope,
    tolerances: EnvelopeTolerances | None = None,
    expected_level: int | None = None,
    expected_param_hash: str | None = None,
) -> EnvelopeGateResult:
    tol = tolerances or EnvelopeTolerances()
    failures: list[str] = []

    exp_level = baseline.level if expected_level is None else expected_level
    exp_hash = baseline.param_hash if expected_param_hash is None else expected_param_hash

    if candidate.level != exp_level:
        failures.append(f"level {candidate.level} != expected {exp_level}")
    if candidate.param_hash != exp_hash:
        failures.append(
            f"param_hash {candidate.param_hash} != expected {exp_hash}"
        )

    mean_limit = baseline.mean_nodes * (1.0 + tol.mean_nodes_rel)
    p95_limit = baseline.p95_nodes * (1.0 + tol.p95_nodes_rel)
    ply_limit = baseline.max_ply + tol.max_ply_abs

    if candidate.mean_nodes > mean_limit + 1e-9:
        failures.append(
            f"mean_nodes {candidate.mean_nodes:.3f} > limit {mean_limit:.3f} "
            f"(baseline {baseline.mean_nodes:.3f}, tol +{100*tol.mean_nodes_rel:.2f}%)"
        )
    if candidate.p95_nodes > p95_limit + 1e-9:
        failures.append(
            f"p95_nodes {candidate.p95_nodes:.3f} > limit {p95_limit:.3f} "
            f"(baseline {baseline.p95_nodes:.3f}, tol +{100*tol.p95_nodes_rel:.2f}%)"
        )
    if candidate.max_ply > ply_limit:
        failures.append(
            f"max_ply {candidate.max_ply} > limit {ply_limit} "
            f"(baseline {baseline.max_ply}, tol +{tol.max_ply_abs})"
        )

    return EnvelopeGateResult(
        passed=not failures,
        failures=failures,
        baseline=baseline.to_dict(),
        candidate=candidate.to_dict(),
        tolerances={
            "mean_nodes_rel": tol.mean_nodes_rel,
            "p95_nodes_rel": tol.p95_nodes_rel,
            "max_ply_abs": tol.max_ply_abs,
            "mean_nodes_limit": mean_limit,
            "p95_nodes_limit": p95_limit,
            "max_ply_limit": ply_limit,
        },
    )
