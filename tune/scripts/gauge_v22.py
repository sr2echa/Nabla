#!/usr/bin/env python3
"""Hessian dump readout: recompute gauge v2.2 decisions (plan §8)."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

try:
    import numpy as np
except ImportError:  # pragma: no cover
    print(
        "error: numpy is required for gauge_v22.py (install with: pip install numpy)",
        file=sys.stderr,
    )
    sys.exit(2)

NF_REF = 1.3989209416731497e-4
GAUGE_RULE = "v2.2"
THETA_NAMES = frozenset({"theta_bat", "theta_fr", "theta_en", "theta_ep"})

PARAM_RANGE: dict[str, tuple[float, float]] = {
    "m_n_mg": (2.5, 4.0),
    "m_n_eg": (2.5, 4.0),
    "m_b_mg": (2.5, 4.0),
    "m_b_eg": (2.5, 4.0),
    "m_r_mg": (4.0, 6.5),
    "m_r_eg": (4.0, 6.5),
    "m_q_mg": (8.0, 11.0),
    "m_q_eg": (8.0, 11.0),
    "alpha_p": (0.0, 2.0),
    "alpha_n": (0.0, 2.0),
    "alpha_b": (0.0, 2.0),
    "alpha_r": (0.0, 2.0),
    "alpha_q": (0.0, 2.0),
    "alpha_k": (0.0, 2.0),
    "lambda": (0.0, 0.5),
    "chi": (0.0, 1.0),
    "mu_n": (0.0, 0.1),
    "mu_b": (0.0, 0.1),
    "mu_r": (0.0, 0.1),
    "mu_q": (0.0, 0.1),
    "w_0": (0.0, 0.1),
    "w_c": (0.0, 0.2),
    "g_0": (0.0, 4.0),
    "gamma_q": (0.0, 2.0),
    "x_0": (0.0, 10.0),
    "sigma_b": (0.1, 4.0),
    "d_max": (0.5, 10.0),
    "xi": (0.0, 3.0),
    "nu_sh": (0.0, 1.0),
    "omega_chk": (0.0, 2.0),
    "g_n": (0.0, 0.2),
    "g_b": (0.0, 0.2),
    "g_r": (0.0, 0.2),
    "g_q": (0.0, 0.2),
    "a_s": (0.5, 6.0),
    "g_k": (0.0, 1.0),
    "h_max_mg": (0.0, 3.0),
    "h_max_eg": (0.0, 3.0),
    "b_rho": (0.0, 1.5),
    "eps_blk": (0.0, 1.0),
    "u_bonus": (0.0, 8.0),
    "eps_k": (0.0, 0.3),
    "psi_b": (0.0, 0.3),
    "psi_i": (0.0, 0.5),
    "psi_d": (0.0, 0.5),
    "delta_tempo": (0.0, 0.3),
}


def range_width(name: str) -> float:
    lo, hi = PARAM_RANGE[name]
    return max(hi - lo, 1e-6)


def freeze_preference(name: str) -> int:
    if name in ("sigma_b", "d_max"):
        return 100
    if name == "g_0":
        return 50
    return 0


def is_excluded_freeze_candidate(name: str) -> bool:
    return name == "chi" or name in THETA_NAMES


def load_values(path: Path) -> dict[str, float]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data.get("values"), dict):
        raw = data["values"]
    elif isinstance(data.get("params"), dict):
        raw = data["params"]
    else:
        skip = {
            "k",
            "rho",
            "param_hash",
            "params_hash",
            "timing",
            "frozen",
            "active",
            "eigenvalues",
            "mse",
            "job",
            "at",
            "gauge_rule",
            "null_tol",
            "noise_floor",
        }
        raw = {k: v for k, v in data.items() if k not in skip and not isinstance(v, dict)}
    out: dict[str, float] = {}
    for k, v in raw.items():
        if isinstance(v, (int, float)):
            out[k] = float(v)
        elif isinstance(v, dict) and "new" in v:
            out[k] = float(v["new"])
    return out


def param_hash_field(path: Path) -> str | None:
    data = json.loads(path.read_text(encoding="utf-8"))
    for key in ("param_hash", "params_hash"):
        if key in data and isinstance(data[key], str):
            return data[key]
    return None


def noise_floor_between(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.max(np.abs(a - b)))


def signed_eigensystem(h: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    evals, evecs = np.linalg.eigh(h)
    order = np.argsort(evals)
    return evals[order], evecs[:, order]


def top5_loadings(col: np.ndarray, names: list[str]) -> list[tuple[str, float]]:
    idx = np.argsort(-np.abs(col))[:5]
    return [(names[i], float(col[i])) for i in idx]


def select_freezes(
    eigenvalues: np.ndarray,
    eigenvectors: np.ndarray,
    names: list[str],
    noise_floor: float,
) -> tuple[list[str], float, list[float], list[dict], int, int]:
    n = len(names)
    max_abs_eig = max(float(np.max(np.abs(eigenvalues))), 1e-30)
    null_tol = 1e-6 * max_abs_eig

    order = np.argsort(eigenvalues)
    frozen_set = [False] * n
    frozen_names: list[str] = []
    below_cut: list[float] = []

    for idx in order:
        lam = float(eigenvalues[idx])
        if abs(lam) >= null_tol:
            continue
        below_cut.append(lam)
        col = eigenvectors[:, idx]
        best: tuple[int, float, int] | None = None
        for r in range(n):
            if frozen_set[r] or is_excluded_freeze_candidate(names[r]):
                continue
            mag = abs(float(col[r]))
            pref = freeze_preference(names[r])
            if best is None:
                best = (r, mag, pref)
                continue
            br, bm, bp = best
            if abs(mag - bm) > 1e-12:
                if mag > bm:
                    best = (r, mag, pref)
            elif pref != bp:
                if pref > bp:
                    best = (r, mag, pref)
            elif names[r] < names[br]:
                best = (r, mag, pref)
        if best is None:
            raise RuntimeError(
                f"gauge v2.2: no eligible knob for below-cut direction λ={lam:.8e} "
                "(χ/θ excluded)"
            )
        r, _, _ = best
        max_mag = float(np.max(np.abs(col)))
        chosen = r
        if names[r] == "g_0":
            for alt in ("sigma_b", "d_max"):
                if alt not in names:
                    continue
                ai = names.index(alt)
                if (
                    not frozen_set[ai]
                    and not is_excluded_freeze_candidate(names[ai])
                    and abs(float(col[ai])) >= 0.5 * max_mag
                ):
                    chosen = ai
                    break
        frozen_set[chosen] = True
        frozen_names.append(names[chosen])

    weak: list[dict] = []
    for i in range(n):
        a = abs(float(eigenvalues[i]))
        if a >= null_tol and a < noise_floor:
            weak.append(
                {
                    "index": i,
                    "lambda": float(eigenvalues[i]),
                    "abs_over_floor": a / max(noise_floor, 1e-30),
                    "top5": top5_loadings(eigenvectors[:, i], names),
                }
            )
    weak.sort(key=lambda w: abs(w["lambda"]))

    n_negative = int(np.sum(eigenvalues < 0))
    n_negative_above_floor = int(
        np.sum((eigenvalues < 0) & (np.abs(eigenvalues) >= noise_floor))
    )

    return (
        frozen_names,
        null_tol,
        below_cut,
        weak,
        n_negative,
        n_negative_above_floor,
    )


def cond_numbers(
    h: np.ndarray,
    eigenvalues: np.ndarray,
    names: list[str],
    frozen: list[str],
) -> tuple[float, float]:
    abs_ev = np.abs(eigenvalues)
    max_e = float(np.max(abs_ev)) if abs_ev.size else 1e-30
    min_e = float(np.min(abs_ev)) if abs_ev.size else 1e-30
    cond_before = max_e / max(min_e, 1e-30)

    frozen_set = set(frozen)
    active_idx = [i for i, n in enumerate(names) if n not in frozen_set]
    m = len(active_idx)
    if m == 0:
        return cond_before, 1.0
    sub = h[np.ix_(active_idx, active_idx)]
    se_vals = np.linalg.eigvalsh(sub)
    mx = max(float(np.max(np.abs(se_vals))), 1e-30)
    mn = float(np.min(np.abs(se_vals)))
    cond_after = mx / max(mn, 1e-30)
    return cond_before, cond_after


def rel_close(a: float, b: float) -> bool:
    den = max(abs(b), 1e-30)
    return abs(a - b) / den <= 1e-12


def fail(msg: str) -> None:
    print(f"ASSERTION FAILED: {msg}", file=sys.stderr)
    raise SystemExit(1)


def main() -> int:
    ap = argparse.ArgumentParser(description="Gauge v2.2 readout from a Hessian dump")
    ap.add_argument("--dump-hessian", type=Path, required=True, help="Hessian dump JSON")
    ap.add_argument("--at", type=Path, required=True, help="Params JSON at Hessian point")
    ap.add_argument("--ref", type=Path, default=None, help="Reference params for movement")
    ap.add_argument(
        "--freezes",
        type=Path,
        default=None,
        help="Hessian job output JSON to cross-check",
    )
    args = ap.parse_args()

    dump = json.loads(args.dump_hessian.read_text(encoding="utf-8"))
    names: list[str] = list(dump["names"])
    coarse = np.array(dump["coarse"], dtype=np.float64)
    fine = np.array(dump["fine"], dtype=np.float64)

    evals_c, evecs_c = signed_eigensystem(coarse)
    evals_f, _ = signed_eigensystem(fine)
    nf_raw = noise_floor_between(coarse, fine)
    labelling_floor = min(nf_raw, NF_REF)

    max_abs = float(np.max(np.abs(evals_c)))
    null_tol = 1e-6 * max_abs
    frozen, null_tol, below_cut, weak, n_neg, n_neg_above = select_freezes(
        evals_c, evecs_c, names, labelling_floor
    )
    cond_before, cond_after = cond_numbers(coarse, evals_c, names, frozen)

    at_hash = param_hash_field(args.at)
    dump_hash = dump.get("params_hash") or dump.get("param_hash")
    if at_hash is None:
        fail(f"--at {args.at} has no param_hash / params_hash field")
    if dump_hash is None:
        fail("dump missing params_hash")
    if dump_hash != at_hash:
        fail(f"dump params_hash {dump_hash!r} != --at {at_hash!r}")

    if args.freezes is not None:
        fj = json.loads(args.freezes.read_text(encoding="utf-8"))
        gr = fj.get("gauge_rule")
        if gr != GAUGE_RULE:
            fail(f"tuner gauge_rule {gr!r} != {GAUGE_RULE!r}")
        nt = fj.get("null_tol")
        if nt is None or not rel_close(float(nt), null_tol):
            fail(f"tuner null_tol {nt!r} != recomputed {null_tol!r}")
        tuner_frozen = list(fj.get("frozen", []))
        if tuner_frozen != frozen:
            fail(f"tuner frozen {tuner_frozen!r} != script {frozen!r}")
        for name in frozen:
            if name == "chi" or name.startswith("theta_"):
                fail(f"illegal freeze: {name!r}")

    at_vals = load_values(args.at)
    ref_vals = load_values(args.ref) if args.ref else None

    print(f"max|λ|        = {max_abs:.8e}")
    print(f"null_tol (cut) = {null_tol:.8e}  (1e-6 × max|λ|)")
    print(f"noise_floor   = {nf_raw:.8e}  (labelling min(raw, nf_ref) = {labelling_floor:.8e})")
    print(f"nf_ref cap    = {NF_REF:.8e}")
    print(f"freeze list ({len(frozen)}): {frozen}")
    print(f"below-cut modes: {len(below_cut)}")
    print(
        f"negative λ: {n_neg} total, {n_neg_above} with |λ| ≥ labelling_floor"
    )
    print(f"cond_before   = {cond_before:.6g}")
    print(f"cond_after    = {cond_after:.6g}")

    print("\nweak-set W (|λ| ∈ [cut, labelling_floor)):")
    if not weak:
        print("  (empty)")
    for w in weak:
        i = w["index"]
        print(
            f"  λ_coarse={evals_c[i]:.8e}  λ_fine={evals_f[i]:.8e}  "
            f"|λ|/nf={w['abs_over_floor']:.4f}"
        )
        print(f"    top loadings: {w['top5']}")
        if ref_vals is not None:
            moves = []
            for nm, loading in w["top5"]:
                if nm not in at_vals or nm not in ref_vals:
                    continue
                delta = (at_vals[nm] - ref_vals[nm]) / range_width(nm)
                moves.append((nm, loading, delta))
            if moves:
                print(f"    range-unit Δ vs --ref (top-5): {moves}")

    if args.freezes is None:
        for name in frozen:
            if name == "chi" or name.startswith("theta_"):
                fail(f"illegal freeze: {name!r}")

    print("\ngauge_v22 readout OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())