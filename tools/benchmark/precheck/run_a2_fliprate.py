#!/usr/bin/env python3
"""Amendment A2 flip-rate pre-check (searches only; run exactly once).

Follows the Project Lead 10:26 procedure verbatim. Does not play games.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import pathlib
import re
import subprocess
import sys
import time
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "benchmark"))

from harness.config import (  # noqa: E402
    BOOK_NOOB_SHUF,
    FASTCHESS,
    NABLA,
    PRIMARY_NODES,
    require_fastchess_183,
    sha256_file,
)
from harness.book import load_shuffle_lock  # noqa: E402
from harness.tuned import discover_param_catalog  # noqa: E402

OUT_DIR = ROOT / "tools" / "benchmark" / "precheck"
START_1BASED = 48_001
END_1BASED = 49_500  # inclusive
N_POS = END_1BASED - START_1BASED + 1  # 1500
NODES = PRIMARY_NODES  # 1_000_000_000
LEVEL = 1

# Declaration order from params.rs (Params::NAMES).
PARAMS_RS_ORDER = [
    "m_n_mg",
    "m_n_eg",
    "m_b_mg",
    "m_b_eg",
    "m_r_mg",
    "m_r_eg",
    "m_q_mg",
    "m_q_eg",
    "alpha_p",
    "alpha_n",
    "alpha_b",
    "alpha_r",
    "alpha_q",
    "alpha_k",
    "lambda",
    "theta_bat",
    "theta_fr",
    "theta_en",
    "theta_ep",
    "chi",
    "mu_n",
    "mu_b",
    "mu_r",
    "mu_q",
    "w_0",
    "w_c",
    "beta_1",
    "beta_2",
    "g_0",
    "gamma_q",
    "x_0",
    "sigma_b",
    "d_max",
    "xi",
    "nu_sh",
    "omega_chk",
    "g_n",
    "g_b",
    "g_r",
    "g_q",
    "a_s",
    "g_k",
    "h_max_mg",
    "h_max_eg",
    "b_rho",
    "theta_pp",
    "eps_blk",
    "u_bonus",
    "eps_k",
    "psi_b",
    "psi_i",
    "psi_d",
    "zeta_1",
    "zeta_2",
    "delta_0",
    "delta_s",
    "delta_tempo",
]

# LINEAR = multiplicative weight of a feature independent of that weight,
# added into an energy term without wrapping the coefficient itself in
# softplus / tanh / logistic / exp / ray-attenuation. Inspected in
# crates/nabla-core/src/energy/*.rs (+ chi excluded: enters Φ then tanh).
LINEAR_SYMS = {
    "m_n_mg",
    "m_n_eg",
    "m_b_mg",
    "m_b_eg",
    "m_r_mg",
    "m_r_eg",
    "m_q_mg",
    "m_q_eg",
    "mu_n",
    "mu_b",
    "mu_r",
    "mu_q",
    "w_0",
    "w_c",
    "beta_1",
    "beta_2",
    "g_n",
    "g_b",
    "g_r",
    "g_q",
    "g_k",
    "eps_blk",
    "u_bonus",
    "eps_k",
    "psi_b",
    "psi_i",
    "psi_d",
    "zeta_1",
    "zeta_2",
    "delta_tempo",
}

LINEAR_DETERMINATION = (
    "A coefficient is LINEAR iff energy/*.rs (and not transport shape) uses it "
    "as a multiplicative weight of a feature that does not depend on that "
    "coefficient, and the weighted term is added into E without further wrapping "
    "that coefficient in softplus/tanh/logistic/exp/attenuation. Excludes "
    "transport (alpha_*, lambda, theta_*, chi), king-breakdown shape "
    "(g_0, gamma_q, x_0, sigma_b, d_max, xi, nu_sh, omega_chk), tropism softening "
    "a_s, passer shape (h_max_*, b_rho, theta_pp), and confinement gate "
    "(delta_0, delta_s). Source of truth: crates/nabla-core/src/energy/*.rs."
)

_BESTMOVE_RE = re.compile(r"^bestmove\s+(\S+)", re.M)
_TEL_RE = re.compile(
    r"info string nabla_telemetry\s+.*?\bbudget_exhausted=(\d+)\b"
    r".*?\bparam_hash=([0-9a-fA-F]+)"
    r"|info string nabla_telemetry\s+.*?\bparam_hash=([0-9a-fA-F]+)"
    r".*?\bbudget_exhausted=(\d+)\b"
)


def wilson_ci(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n <= 0:
        return (0.0, 1.0)
    p = k / n
    z2 = z * z
    denom = 1.0 + z2 / n
    centre = (p + z2 / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def linear_knob_order() -> list[str]:
    """Param_mu_n first, then remaining LINEAR knobs in params.rs declaration order."""
    rest = [s for s in PARAMS_RS_ORDER if s in LINEAR_SYMS and s != "mu_n"]
    return ["mu_n"] + rest


def load_positions() -> tuple[list[str], str, str]:
    lock = load_shuffle_lock()["books"]["noob_3moves"]
    path = BOOK_NOOB_SHUF
    digest = sha256_file(path)
    if digest != lock["shuffled_sha256"]:
        raise RuntimeError(
            f"shuffled noob SHA mismatch: got {digest}, want {lock['shuffled_sha256']}"
        )
    if int(lock["shuffle_seed"]) != 20261208:
        raise RuntimeError(f"unexpected shuffle seed {lock['shuffle_seed']}")
    lines = [
        ln.strip()
        for ln in path.read_text(encoding="utf-8", errors="replace").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    chunk = lines[START_1BASED - 1 : END_1BASED]
    if len(chunk) != N_POS:
        raise RuntimeError(f"expected {N_POS} positions, got {len(chunk)}")
    blob = ("\n".join(chunk) + "\n").encode()
    return chunk, hashlib.sha256(blob).hexdigest(), digest


def _parse_batch(stdout: str, n: int) -> list[dict[str, Any]]:
    moves = _BESTMOVE_RE.findall(stdout)
    # Telemetry lines: prefer full structured parse.
    tel_lines = [
        ln for ln in stdout.splitlines() if "info string nabla_telemetry" in ln
    ]
    if len(moves) != n:
        raise RuntimeError(f"bestmove count {len(moves)} != {n}")
    if len(tel_lines) != n:
        raise RuntimeError(f"telemetry count {len(tel_lines)} != {n}")
    rows = []
    for mv, tel in zip(moves, tel_lines):
        m_ex = re.search(r"budget_exhausted=(\d+)", tel)
        m_ph = re.search(r"param_hash=([0-9a-fA-F]+)", tel)
        if not m_ex or not m_ph:
            raise RuntimeError(f"unparseable telemetry: {tel[:200]!r}")
        rows.append(
            {
                "bestmove": mv,
                "budget_exhausted": int(m_ex.group(1)),
                "param_hash": m_ph.group(1),
                "telemetry": tel,
            }
        )
    return rows


def search_engine(
    fens: list[str],
    *,
    extra_options: dict[str, int] | None,
    nabla_bin: pathlib.Path = NABLA,
) -> list[dict[str, Any]]:
    cmds = [
        "uci",
        f"setoption name Level value {LEVEL}",
        "setoption name Temperature value 0",
        "setoption name Telemetry value true",
    ]
    if extra_options:
        for k, v in extra_options.items():
            cmds.append(f"setoption name {k} value {v}")
    cmds.append("isready")
    for fen in fens:
        cmds += [
            "ucinewgame",
            "isready",
            f"position fen {fen}",
            f"go nodes {NODES}",
        ]
    cmds.append("quit")
    proc = subprocess.run(
        [str(nabla_bin)],
        input="\n".join(cmds) + "\n",
        capture_output=True,
        text=True,
        timeout=max(120, 3 * len(fens)),
        check=False,
        cwd=str(ROOT),
    )
    if proc.returncode != 0:
        raise RuntimeError(f"nabla exit {proc.returncode}: {(proc.stderr or '')[:500]}")
    return _parse_batch(proc.stdout or "", len(fens))


def flip_stats(
    ref: list[dict[str, Any]], cand: list[dict[str, Any]]
) -> dict[str, Any]:
    if any(r["budget_exhausted"] != 0 for r in ref + cand):
        raise RuntimeError("INVALID: budget_exhausted ≠ 0 in pre-check searches")
    n = len(ref)
    diffs = sum(1 for a, b in zip(ref, cand) if a["bestmove"] != b["bestmove"])
    f = diffs / float(n)
    lo, hi = wilson_ci(diffs, n)
    return {
        "n": n,
        "n_diff": diffs,
        "f": f,
        "wilson95_lo": lo,
        "wilson95_hi": hi,
    }


def _resolve_output_paths(force_new_precheck_id: str | None) -> tuple[pathlib.Path, pathlib.Path]:
    """Refuse to overwrite committed a2_result.json / a2_scan.csv unless forced to a new id."""
    default_scan = OUT_DIR / "a2_scan.csv"
    default_result = OUT_DIR / "a2_result.json"
    if force_new_precheck_id:
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in force_new_precheck_id)
        if not safe or safe != force_new_precheck_id:
            raise SystemExit(
                "--force-new-precheck-id must be alphanumeric/[-_] only "
                f"(got {force_new_precheck_id!r})"
            )
        scan = OUT_DIR / f"a2_scan_{safe}.csv"
        result = OUT_DIR / f"a2_result_{safe}.json"
        if scan.exists() or result.exists():
            raise SystemExit(
                f"refusing to overwrite existing precheck id outputs: {scan.name}, {result.name}"
            )
        return scan, result
    if default_scan.exists() or default_result.exists():
        raise SystemExit(
            "refusing to overwrite existing tools/benchmark/precheck/a2_result.json "
            "or a2_scan.csv (Amendment A2: single pre-check). Pass "
            "--force-new-precheck-id <id> to write distinct filenames."
        )
    return default_scan, default_result


def main(argv: list[str] | None = None) -> None:
    import argparse

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--force-new-precheck-id",
        type=str,
        default=None,
        help=(
            "write a2_scan_<id>.csv and a2_result_<id>.json instead of the "
            "canonical filenames; required if those already exist"
        ),
    )
    args = ap.parse_args(argv)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    scan_path, result_path = _resolve_output_paths(args.force_new_precheck_id)
    t0 = time.time()
    knobs = [f"Param_{s}" for s in linear_knob_order()]
    print("LINEAR knob scan order (recorded BEFORE scanning):", flush=True)
    print(", ".join(knobs), flush=True)
    print("LINEAR determination:", LINEAR_DETERMINATION, flush=True)

    fens, pos_sha, book_sha = load_positions()
    print(f"positions {START_1BASED}-{END_1BASED}: n={len(fens)} sha256={pos_sha}", flush=True)
    print(f"book sha256={book_sha}", flush=True)

    catalog = discover_param_catalog(nabla_bin=NABLA, require_live_uci=True)
    fc_meta = require_fastchess_183()
    binary_sha = sha256_file(NABLA)
    harness_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    bench = subprocess.check_output([str(NABLA), "bench", "0"], text=True)
    ref_hash = next(
        ln.split(":")[-1].strip()
        for ln in bench.splitlines()
        if ln.startswith("Parameter hash")
    )
    print(f"reference param_hash={ref_hash}", flush=True)

    print("determinism control: reference vs reference…", flush=True)
    ref_a = search_engine(fens, extra_options=None)
    ref_b = search_engine(fens, extra_options=None)
    det = flip_stats(ref_a, ref_b)
    if det["f"] != 0.0:
        raise SystemExit(
            f"INVALID: reference vs reference flip rate {det['f']} ≠ 0 "
            f"(diffs={det['n_diff']})"
        )
    if any(r["param_hash"] != ref_hash for r in ref_a):
        raise SystemExit("INVALID: reference param_hash drift vs nabla bench 0")
    print(f"determinism OK f=0 (n={det['n']})", flush=True)

    steps = 0
    selected: dict[str, Any] | None = None
    rows: list[dict[str, Any]] = []

    with scan_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(
            fh,
            fieldnames=[
                "knob",
                "delta_milli",
                "sign",
                "candidate_milli",
                "f",
                "n_diff",
                "n",
                "wilson95_lo",
                "wilson95_hi",
                "outcome",
            ],
        )
        w.writeheader()

        for knob in knobs:
            if selected is not None:
                break
            info = catalog[knob]
            default = int(info["default"])
            lo_b, hi_b = int(info["min"]), int(info["max"])
            print(f"--- scanning {knob} default={default} range=[{lo_b},{hi_b}]", flush=True)
            knob_failed = True
            delta = 1
            while True:
                cand_plus = default + delta
                if cand_plus <= hi_b:
                    sign = +1
                    cand_milli = cand_plus
                else:
                    cand_minus = default - delta
                    if cand_minus < lo_b:
                        print(f"  range exhausted for {knob} at Δ={delta}", flush=True)
                        break
                    sign = -1
                    cand_milli = cand_minus
                steps += 1
                cand_rows = search_engine(
                    fens, extra_options={knob: cand_milli}
                )
                st = flip_stats(ref_a, cand_rows)
                outcome = "continue"
                if st["f"] >= 0.02:
                    if st["f"] <= 0.05:
                        outcome = "SELECT"
                        selected = {
                            "knob": knob,
                            "delta_milli": delta,
                            "sign": sign,
                            "candidate_milli": cand_milli,
                            "f": st["f"],
                            "wilson95": [st["wilson95_lo"], st["wilson95_hi"]],
                            "n_diff": st["n_diff"],
                            "n": st["n"],
                        }
                        knob_failed = False
                    else:
                        outcome = "FAIL_over_5pct"
                        knob_failed = True
                row = {
                    "knob": knob,
                    "delta_milli": delta,
                    "sign": sign,
                    "candidate_milli": cand_milli,
                    "f": f"{st['f']:.6f}",
                    "n_diff": st["n_diff"],
                    "n": st["n"],
                    "wilson95_lo": f"{st['wilson95_lo']:.6f}",
                    "wilson95_hi": f"{st['wilson95_hi']:.6f}",
                    "outcome": outcome,
                }
                w.writerow(row)
                fh.flush()
                rows.append(row)
                print(
                    f"  Δ={delta:+d} sign={sign:+d} milli={cand_milli} "
                    f"f={st['f']:.4%} CI=[{st['wilson95_lo']:.4%},{st['wilson95_hi']:.4%}] "
                    f"→ {outcome}",
                    flush=True,
                )
                if outcome in ("SELECT", "FAIL_over_5pct"):
                    break
                delta += 1
            if selected is not None:
                break
            if knob_failed:
                print(f"  knob {knob} FAILED", flush=True)

    result = {
        "amendment": "A2",
        "procedure": "PL 10:26 flip-rate pre-check (searches only)",
        "selected": selected,
        "knob_list": knobs,
        "linear_determination": LINEAR_DETERMINATION,
        "steps_scanned": steps,
        "position_list_sha256": pos_sha,
        "position_range_1based": [START_1BASED, END_1BASED],
        "position_n": N_POS,
        "book": "tools/bench-bin/noob_3moves.epd.shuf",
        "book_shuffled_sha256": book_sha,
        "book_shuffle_seed": 20261208,
        "reference_param_hash": ref_hash,
        "determinism_control_f": 0.0,
        "level": LEVEL,
        "temperature": 0,
        "nodes": NODES,
        "harness_commit": harness_sha,
        "binary_sha256": binary_sha,
        "fastchess_sha256": fc_meta["fastchess_sha256"],
        "fastchess_version": fc_meta["fastchess_version"],
        "scan_csv": str(scan_path.relative_to(ROOT)),
        "elapsed_s": round(time.time() - t0, 1),
        "note": "No games; no A′ run. Do not edit step range or redo after results.",
    }
    result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2), flush=True)
    if selected is None:
        print("NO KNOB SELECTED", flush=True)
    else:
        print(
            f"SELECTED {selected['knob']} Δ={selected['delta_milli']} "
            f"sign={selected['sign']:+d} f={selected['f']:.4%}",
            flush=True,
        )


if __name__ == "__main__":
    main(None)
