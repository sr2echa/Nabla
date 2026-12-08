# SPRT evidence (fastchess 1.8.3 / d7b47e8)

Plumbing only. Openings outside every registered audit slice
(`noob.shuf` indices ≥ 49,501). Not a measurement.

Each log has a matching `.cmd.txt`, `.meta.json` (binary SHA256s, param_hashes,
epd SHA + index range, **`stdout_sha256`**), and `.epd`. Every `*.stdout.txt`
is **byte-exact raw** fastchess output — never edit it; add a separate
`*.filtered.txt` (naming the filter) if a cleaned view is needed.

## Binaries (all three smokes)

| Binary | SHA256 |
| --- | --- |
| fastchess 1.8.3 (`d7b47e8`) | `091bf93dcf08e15d14b77bc2374d0a423982b32200e8add69f17bace3a34b31f` |
| nabla (`target/release/nabla`) | `b232d7fe26bccc25bc0ea39781cfcacbab25263fdf76bb009085e40fd9d9d398` |

## Logs

### 1. `sprt_cap.stdout.txt` — NaN / single-bin (does **not** settle 3d)

Identical engines, wide SPRT `elo0=-1000 elo1=1000` normalized, `-rounds 2`.
See `sprt_cap.cmd.txt` / `sprt_cap.meta.json` / `sprt_cap.epd`.

```text
Ptnml(0-2): [0, 0, 2, 0, 0], WL/DD Ratio: inf
LLR: -nan (nan%) (-2.94, 2.94) [-1000.00, 1000.00]
Finished match
```

No stop line. LLR is NaN → harness marks INVALID (every NaN comparison is false,
so this log cannot settle the finite mid-band case).

### 2. `sprt_cap_finite.stdout.txt` — finite LLR between bounds (settles 3d)

Baseline vs `Param_mu_n=43`, logistic `[0,10]`, α=0.00625 β=0.05, `-rounds 16`.
See `sprt_cap_finite.cmd.txt` / `sprt_cap_finite.meta.json` / `sprt_cap_finite.epd`.

```text
Ptnml(0-2): [3, 0, 11, 2, 0], WL/DD Ratio: inf
LLR: -0.42 (-13.9%) (-2.99, 5.02) [0.00, 10.00]
Finished match
```

≥2 occupied bins; finite LLR inside bounds; **no** `SPRT (…) completed` stop at
the cap. Harness: at-cap continue (finite) → INCONCLUSIVE.

### 3. `sprt_stop_early.stdout.txt` — live early stop (anchored regex)

Level 0 vs Level 1, loose logistic `elo0=0 elo1=50` α=β=0.2, `-rounds 32`.
See `sprt_stop_early.cmd.txt` / `sprt_stop_early.meta.json` / `sprt_stop_early.epd`.

Exact stop line:

```text
SPRT ([0.00, 50.00]) completed - H0 was accepted
```

Stopped at 18 games (before the 64-game cap). Resolver must parse this line and
return `accept_h0` when exact LLR agrees.
