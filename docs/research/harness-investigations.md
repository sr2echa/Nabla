# Harness investigations (bench/harness-v1)

## (a) Ordo `Draw rate (equal opponents) = 50.00 % +/- 0.00`

Source line: [`benchmarks/results/ordo_report.txt`](../../benchmarks/results/ordo_report.txt) L20.

Ordo was invoked as:

```text
ordo -q -W -M -p exp2_pool_all.pgn -m anchors.csv -s 1000 -c ordo_ratings.csv -o ordo_report.txt
```

(`tools/benchmark/run_suite.py`, Exp 2).

**Root cause (confirmed against Ordo 1.0 `-h`):**

| Switch | Meaning |
| --- | --- |
| `-d <value>` | Draw rate value % (**default = 50.0**) |
| `-k <value>` | Draw rate uncertainty % (**default = 0.0**) |
| `-D` | **Automatically adjust** (estimate) the draw rate |
| `-W` | Automatically adjust white advantage |
| `-M` | Force maximum-likelihood estimation for ratings |

Exp 2 passed **`-W -M` but not `-D`**. Therefore the equal-opponent draw rate stayed at Ordo's prior of **50.0% with uncertainty 0.0%**, which prints exactly:

```text
Draw rate (equal opponents) = 50.00 % +/- 0.00
```

Meanwhile `-W` did estimate white advantage (`10.11 +/- 4.53`). This is **not** evidence that half of equal-strength games drew; it is the unestimated default. A follow-up fit should add `-D` (or set `-d`/`-k` from near-equal empirical pairs).

## (b) Stockfish anchor games: 560 (comment) vs 580 (report)

| Source | Value |
| --- | ---: |
| Comment in `run_suite.py` L493 | "560 games total" |
| Sum of SF pairing rounds × 2 | **580** |
| `exp2_elo_pool.json` → `sf_games` | 580 |
| Report table header (§4.1) | "580 Stockfish Anchor Games" |
| Ordo `PLAYED` sum for SF-* | 60+160+200+160 = **580** |

Pairings (rounds → games):

| Pairing | Rounds | Games |
| --- | ---: | ---: |
| Nabla-L2 vs SF-1320 | 50 | 100 |
| Nabla-L2 vs SF-1500 | 50 | 100 |
| Nabla-L2 vs SF-1700 | 50 | 100 |
| Nabla-L1 vs SF-1320 | 30 | 60 |
| Maia-1500 vs SF-1500 | 50 | 100 |
| Maia-1900 vs SF-1700 | 30 | 60 |
| Maia-1900 vs SF-1900 | 30 | 60 |
| **Total** | **290** | **580** |

**Explanation:** The report and the JSON counter are correct (**580**). The inline comment is stale: 560 = 580 − 20, i.e. it matches the total if the final `Maia-1900 vs SF-1900` pairing were 20 rounds (40 games) instead of 30 (60). Likely the pairing was increased from 20→30 rounds without updating the comment. No results file is wrong; only the comment is.

---

Generated during harness v1 bring-up (Ordo 1.0 `-h` on the Linux binary).

---

## (c) Evaluator N-A…N-F binding (2026-12-08)

See [`harness-registration.md`](harness-registration.md). Summary:

- Primary track: `tc=10+0.1 nodes=1000000000`; per-move `budget_exhausted` log + ≥1k replay.
- H5 one-build placeholders in `h5_build.json`; merge/ship on H5 only; α scoped to sequential/TOST; H2 = intersection.
- H5 truncate at 20 000 rounds with 98.75% CI fallback; expected games ~8–40k; +5 power ≈40%.
- Seeded book shuffle + `order=sequential`; refuse `order=random` on confirmatory.
- A-vs-A → determinism (all pairs 1-1) + A-vs-A′ (`Param_chi` 350→351) + σ_pg@T=0 ≥500 pairs.
