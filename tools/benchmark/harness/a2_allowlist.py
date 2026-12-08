"""Amendment A2 allowlist: A′ may only use the committed pre-check selection."""

from __future__ import annotations

import hashlib
import json
import pathlib
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[3]
A2_RESULT_PATH = ROOT / "tools" / "benchmark" / "precheck" / "a2_result.json"

# SHA256 of the committed tools/benchmark/precheck/a2_result.json (prefix c3fab4aa…7023).
A2_RESULT_SHA256 = (
    "c3fab4aa4777691f4c3e990a489fc7c5e7fb2712b66a88ac55bbeaee0c277023"
)

# Pre-check position set (rev1 M1): same 1,500 as Amendment A2 §1.
A2_POS_START_1BASED = 48_001
A2_POS_END_1BASED = 49_500
A2_POS_N = A2_POS_END_1BASED - A2_POS_START_1BASED + 1  # 1500
A2_POS_LIST_SHA256 = "b96398729e2b94fddf771eac7f85d29f81a00cc6bd375c7dea169b6567d17687"
A2_GATE_ROLE = (
    "active-perturbation check: confirms the Param_mu_n +3 change is live on "
    "the pre-check positions; NOT evidence of sensitivity (sensitivity evidence "
    "is the A′ game result under §9.5)"
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def assert_a2_result_pin(path: pathlib.Path | None = None) -> bytes:
    """Refuse (before parse) unless file bytes match the pinned SHA256."""
    p = pathlib.Path(path) if path else A2_RESULT_PATH
    if not p.is_file():
        raise RuntimeError(f"A2 allowlist missing: {p}")
    raw = p.read_bytes()
    digest = sha256_bytes(raw)
    if digest != A2_RESULT_SHA256:
        raise RuntimeError(
            f"A2 a2_result.json SHA256 mismatch: got {digest}, "
            f"expected pinned {A2_RESULT_SHA256} ({p}). Refuse before parse."
        )
    return raw


def parse_a2_selected(data: dict[str, Any], *, source: str) -> dict[str, Any]:
    sel = data.get("selected")
    if not isinstance(sel, dict):
        raise RuntimeError(f"A2 result has no selected knob: {source}")
    for key in ("knob", "delta_milli", "sign", "candidate_milli"):
        if key not in sel:
            raise RuntimeError(f"A2 selected missing {key!r} in {source}")
    return {
        "knob": str(sel["knob"]),
        "delta_milli": int(sel["delta_milli"]),
        "sign": int(sel["sign"]),
        "candidate_milli": int(sel["candidate_milli"]),
        "source": source,
        "raw": sel,
    }


def load_a2_selected(path: pathlib.Path | None = None) -> dict[str, Any]:
    """Load selected from the pinned a2_result.json (hash-checked before parse)."""
    p = pathlib.Path(path) if path else A2_RESULT_PATH
    raw = assert_a2_result_pin(p)
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise RuntimeError(f"A2 result root must be an object: {p}")
    source = str(p.relative_to(ROOT) if p.is_relative_to(ROOT) else p)
    return parse_a2_selected(data, source=source)


def cross_check_candidate_milli(
    sel: dict[str, Any],
    *,
    catalog_default_milli: int,
) -> None:
    """Refuse unless candidate_milli == live catalog default + sign·delta_milli."""
    want = int(catalog_default_milli) + int(sel["sign"]) * int(sel["delta_milli"])
    got = int(sel["candidate_milli"])
    if got != want:
        raise RuntimeError(
            f"A2 candidate_milli cross-check failed: selected.candidate_milli={got} "
            f"!= catalog_default({catalog_default_milli}) + sign({sel['sign']:+d})"
            f"·delta({sel['delta_milli']}) = {want}"
        )


def require_a2_allowlisted_perturbation(
    *,
    param: str,
    perturb_milli: int,
    catalog_default_milli: int,
    path: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Refuse unless CLI matches pinned selected and candidate_milli cross-checks.

    Checks, in order:
    1. File SHA256 pin (before parse).
    2. CLI --param / signed --perturb-milli match selected.knob / sign·delta.
    3. selected.candidate_milli == catalog_default + sign·delta_milli.
    """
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
    cross_check_candidate_milli(sel, catalog_default_milli=catalog_default_milli)
    return sel


def prefer_result_json(res_dir: pathlib.Path, stem: str) -> pathlib.Path | None:
    """Return the current outcome file after order-aware finalize (N1).

    After ``finalize_run_outcome``, at most one of ``.json`` / ``.INVALID.json``
    remains as the live result. If a legacy tree still has both, prefer the newer
    mtime (never silently delete).
    """
    invalid = res_dir / f"{stem}.INVALID.json"
    good = res_dir / f"{stem}.json"
    if good.is_file() and invalid.is_file():
        return good if good.stat().st_mtime >= invalid.stat().st_mtime else invalid
    if good.is_file():
        return good
    if invalid.is_file():
        return invalid
    return None


def ensure_no_stale_success_beside_invalid(res_dir: pathlib.Path, stem: str) -> None:
    """Deprecated no-op shim.

    N1: deleting success whenever INVALID exists erased a later pass. Use
    ``harness.match.finalize_run_outcome`` (order-aware supersession) instead.
    """
    return None
