#!/usr/bin/env python3
"""Loss-accuracy (math.fsum) and 1/2/8-thread bit-identity checks (plan §7)."""

from __future__ import annotations

import argparse
import json
import math
import os
import struct
import subprocess
import sys
from pathlib import Path


def run_dump(nabla_tune: Path, epd: Path, threads: int, out: Path) -> dict:
    env = os.environ.copy()
    env["RAYON_NUM_THREADS"] = str(threads)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(nabla_tune),
        "--check-numerics",
        "--epd",
        str(epd),
        "--dump-path",
        str(out),
    ]
    subprocess.check_call(cmd, env=env)
    return json.loads(out.with_suffix(".json").read_text())


def fsum_check(sqerrs_path: Path, mse_rust: float) -> dict:
    raw = sqerrs_path.read_bytes()
    n = len(raw) // 8
    errs = list(struct.unpack(f"<{n}d", raw))
    s = math.fsum(errs)
    mse = s / n
    rel = abs(mse - mse_rust) / max(abs(mse_rust), 1e-30)
    return {
        "n": n,
        "mse_fsum": mse,
        "mse_rust": mse_rust,
        "rel_err": rel,
        "pass": rel <= 1e-12,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--nabla-tune", type=Path, default=Path("target/release/nabla-tune"))
    ap.add_argument("--epd", type=Path, default=Path("tune/data/sample_20k.epd"))
    ap.add_argument("--out-dir", type=Path, default=Path("tune/out/numerics"))
    args = ap.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)

    metas = {}
    for t in (1, 2, 8):
        dump = args.out_dir / f"sqerrs_t{t}.bin"
        print(f"=== threads={t} ===", flush=True)
        metas[t] = run_dump(args.nabla_tune, args.epd, t, dump)

    ref = metas[1]
    bit_ok = True
    for t in (2, 8):
        same_mse = metas[t]["mse_bits"] == ref["mse_bits"]
        same_g = metas[t]["grad_sha256"] == ref["grad_sha256"]
        print(f"t={t}: mse_bits_match={same_mse} grad_sha_match={same_g}", flush=True)
        bit_ok = bit_ok and same_mse and same_g

    fsum = fsum_check(args.out_dir / "sqerrs_t1.bin", ref["mse"])
    print("fsum:", json.dumps(fsum, indent=2), flush=True)
    print(f"thread_bit_identity_pass={bit_ok}", flush=True)
    print(f"fsum_pass={fsum['pass']}", flush=True)

    report = {
        "thread_bit_identity_pass": bit_ok,
        "fsum": fsum,
        "metas": {str(k): v for k, v in metas.items()},
    }
    (args.out_dir / "numerics_report.json").write_text(json.dumps(report, indent=2) + "\n")
    return 0 if bit_ok and fsum["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
