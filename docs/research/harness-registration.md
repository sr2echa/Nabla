# Harness registration (Evaluator N-A…N-F)

Committed **before** any confirmatory games. Machine-readable twin:
[`tools/benchmark/harness/registration.py`](../../tools/benchmark/harness/registration.py)
and [`h5_build.json`](../../tools/benchmark/harness/h5_build.json).

## Decision authority (N-A)

- **Merge / ship follows H5 only.** Exploratory nElo [0, 5] α=0.05 is
  information-only and cannot override H5.
- One H5 build: fill `commit` + `param_hash` in `h5_build.json` once the Engineer
  hands over `tuned.uci`, **commit that file**, then run games. The harness
  refuses `run-h5` while placeholders remain.
- Method is **Bonferroni**, not Holm. Protocol α=0.00625 applies to
  **sequential / TOST** designs only (protocol L151–153).
- Sequential/TOST family: H2, H3, H5, H7. **H2 is one intersection test**
  (accept only if both Levels 0 and 1 accept). H1, H4, H6, H9 stay fixed-n 95% CI
  (outside the α=0.00625 Bonferroni set).
- H5 itself runs at the **registered** protocol α=`0.05/8 = 0.00625`
  (hypotheses-and-protocol.md L140–144); that number is not amended here.

## Primary track (N-B)

Both engines receive:

```text
tc=10+0.1 nodes=1000000000
```

`go nodes` takes precedence over the soft clock→node conversion in
`nabla-uci` (≈27 160 nodes at 10+0.1 alone). Zero `budget_exhausted` is required
on every logged decision; the per-move JSONL records `budget_exhausted`, and a
post-hoc replay of ≥1 000 logged positions with `go nodes 1000000000` must show
none. Level 2 must not fall back to Level 1 via the <100 ms clock path.

## H5 truncation and power (N-C, N-F)

| Item | Value |
| --- | --- |
| SPRT | logistic Elo [0, 10], α=0.00625, β=0.05, Level 1, T=0 |
| Truncation | **20 000 rounds** (40 000 games), pre-registered |
| Fallback if undecided | **98.75%** two-sided logistic-Elo CI (keeps α=0.00625): accept H₁ iff CI lower > 0; accept H₀ iff CI upper < 10; else inconclusive |
| Expected games band | **~8–40k** (N-F; includes midpoint p90 ≈37.9k at true +5) |
| Undecided at 20k rounds, true +10 | ≈0.25% (Evaluator mc2.py) |
| Power at true +10 | ≈0.95–0.97 |
| Power / accept-H₁ at true +5 | ≈0.37–0.42 (Wald / MC) — a real but smaller gain must not be read as “failed” |

The exploratory α=0.00625 nElo test is **dropped** (would need a second disjoint
book past 34 700 openings). Exploratory α=0.05 remains informational only.

Wald expected games for nElo [0, 5] α=β=0.05: ≈26–28k at H₁ (Wald 25.6k; MC ≈27.8k).

## Opening order (N-D)

1. Shuffle `8moves_v3.pgn` once with seed `20261208`.
2. Record `book_sha256` and `order_sha256` in the shuffle meta JSON.
3. Confirmatory runs use `order=sequential` on the shuffled book.
4. **Refuse** `order=random` on confirmatory runs.
5. 20 000 rounds from 34 700 openings with replacement ⇒ ~24% duplicate pairs
   (expected); sequential walk still records starting-FEN counts.

## A-vs-A validation (N-E)

Budgets that used Exp 0 σ_pg (T=30, 4+0.04) do **not** apply at judging T=0.

| Check | What |
| --- | --- |
| (i) Determinism | Identical engines, T=0, primary track: expect **all pairs 1-1** (ptnml only middle bin) |
| (ii) A-vs-A′ | Smallest `Param_*` step (`Param_chi` 350→351) through SPRT; report LLR and Elo CI |
| (iii) σ_pg@T=0 | ≥500 pairs tuned-vs-baseline (or A′) at T=0; recompute SPRT caps from that σ_pg before locking N |

Stand-in measurement on this branch (L0, T=0, primary track, `Param_chi` 350 vs 0,
500 pairs): **σ_pg ≈ 0.249** (ptnml `[21,15,415,15,34]`). Exp 0 T=30 values
(~0.42–0.50) must not be reused. Re-measure with real tuned vs baseline before
locking N. The smallest `Param_chi` step (350→351) produced no game-level
divergence on sampled L0/L1 openings (SPRT continues near LLR≈0); use it as the
A-vs-A′ smoke and a larger stand-in / tuned build for σ_pg.

Identical deterministic engines yield only 0.5-point pairs; the SPRT LLR is
undefined — that is why (i) and (ii) are separate.
