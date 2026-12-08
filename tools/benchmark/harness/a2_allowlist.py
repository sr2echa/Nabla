"""Amendment A2 allowlist: A′ may only use the committed pre-check selection."""

from __future__ import annotations

import json
import pathlib
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[3]
A2_RESULT_PATH = ROOT / "tools" / "benchmark" / "precheck" / "a2_result.json"

# Pre-check position set (rev1 M1): same 1,500 as Amendment A2 §1.
A2_POS_START_1BASED = 48_001
A2_POS_END_1BASED = 49_500
A2_POS_N = A2_POS_END_1BASED - A2_POS_START_1BASED + 1  # 1500
A2_POS_LIST_SHA256 = "b96398729e2b94fddf771eac7f85d29f81a00cc6bd375c7dea169b6567d17687"
A2_GATE_ROLE = (
    "perturbation-active check on the pre-check set; not an independent replication"
)


def load_a2_selected(path: pathlib.Path | None = None) -> dict[str, Any]:
    p = pathlib.Path(path) if path else A2_RESULT_PATH
    if not p.is_file():
        raise RuntimeError(f"A2 allowlist missing: {p}")
    data = json.loads(p.read_text(encoding="utf-8"))
    sel = data.get("selected")
    if not isinstance(sel, dict):
        raise RuntimeError(f"A2 result has no selected knob: {p}")
    for key in ("knob", "delta_milli", "sign"):
        if key not in sel:
            raise RuntimeError(f"A2 selected missing {key!r} in {p}")
    return {
        "knob": str(sel["knob"]),
        "delta_milli": int(sel["delta_milli"]),
        "sign": int(sel["sign"]),
        "candidate_milli": sel.get("candidate_milli"),
        "source": str(p.relative_to(ROOT) if p.is_relative_to(ROOT) else p),
        "raw": sel,
    }


def require_a2_allowlisted_perturbation(
    *,
    param: str,
    perturb_milli: int,
    path: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Refuse unless (knob, |Δ|, sign) matches a2_result.json selected exactly."""
    sym = param if str(param).startswith("Param_") else f"Param_{param}"
    sel = load_a2_selected(path)
    want_delta = int(sel["delta_milli"])
    want_sign = int(sel["sign"])
    if want_sign not in (-1, 1):
        raise RuntimeError(f"A2 selected.sign must be ±1, got {want_sign}")
    got = int(perturb_milli)
    if got == 0:
        raise RuntimeError("refuse --perturb-milli 0; must match A2 selected exactly")
    got_sign = 1 if got > 0 else -1
    got_delta = abs(got)
    if (
        sym != sel["knob"]
        or got_delta != want_delta
        or got_sign != want_sign
    ):
        raise RuntimeError(
            "A′ refuse perturbation not on the A2 allowlist: "
            f"got (knob={sym!r}, delta_milli={got_delta}, sign={got_sign:+d}); "
            f"allowlisted selected from {sel['source']}: "
            f"(knob={sel['knob']!r}, delta_milli={want_delta}, sign={want_sign:+d}). "
            "Only the committed a2_result.json selection is accepted."
        )
    return sel
