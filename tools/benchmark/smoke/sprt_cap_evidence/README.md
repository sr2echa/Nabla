# SPRT round-cap evidence (fastchess 1.8.3 / d7b47e8)

Plumbing only. Openings outside every registered audit slice
(`noob.shuf` indices 49,501+). Not a measurement.

## Binary

- fastchess SHA256 `091bf93dcf08e15d14b77bc2374d0a423982b32200e8add69f17bace3a34b31f`
- `fastchess alpha 1.8.3 compiled for ubuntu-22.04 20261107-d7b47e8 (CI)`

## Logs

### 1. `sprt_cap.stdout.txt` — NaN / single-bin (does **not** settle 3d)

Identical engines, wide SPRT `elo0=-1000 elo1=1000` normalized, `-rounds 2`
(4 games), `nodes=10000`.

Final:

```text
Games: 4, Wins: 2, Losses: 2, Draws: 0, Points: 2.0 (50.00 %)
Ptnml(0-2): [0, 0, 2, 0, 0], WL/DD Ratio: inf
LLR: -nan (nan%) (-2.94, 2.94) [-1000.00, 1000.00]
Finished match
```

Shows: no `SPRT (…) completed` stop line at the cap, but LLR is NaN (every
NaN comparison is false), so this log cannot settle the finite mid-band case.

### 2. `sprt_cap_finite.stdout.txt` — finite LLR between bounds (settles 3d)

`Nabla-base` (v0.1) vs `Nabla-mu43` (`Param_mu_n=43`, A2 candidate), Level 1,
`nodes=50000`, `-rounds 16` (32 games), SPRT `elo0=0 elo1=10` **logistic**,
`alpha=0.00625` `beta=0.05` (registered bound style), openings from
`sprt_cap_finite.epd` (outside every registered slice).

Final:

```text
Games: 32, Wins: 13, Losses: 17, Draws: 2, Points: 14.0 (43.75 %)
Ptnml(0-2): [3, 0, 11, 2, 0], WL/DD Ratio: inf
LLR: -0.42 (-13.9%) (-2.99, 5.02) [0.00, 10.00]
Finished match
```

Shows:

- ≥2 occupied pentanomial bins (`3`, `11`, `2`)
- **finite** LLR `-0.42` strictly between the bounds `(-2.99, 5.02)`
- **no** `SPRT (…) completed - H0/H1 was accepted` line at the cap

Harness rule (independent of the print): at the cap, verdict comes from the
exact LLR vs the bounds; continue ⇒ INCONCLUSIVE, never accept. A NaN/inf LLR
from either fastchess or the exact recompute makes the run INVALID.
