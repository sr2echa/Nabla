# Harness registration (Amendment A1-rev1)

**Amendment A1 dated 2026-12-08 08:45 IST; rev1 clock + selector.**

Machine-readable twin:
[`registration.py`](../../tools/benchmark/harness/registration.py),
[`h5_build.json`](../../tools/benchmark/harness/h5_build.json).

## Primary track (confirmatory + sigma)

**Nodes-only, no `tc=`, period:**

```text
nodes=1000000000
```

- Binding search limit is `go nodes`. Clock-only at `10+0.1` soft-caps L2 at
  **27 160** nodes (integer division) — never use that for judging.
- **Post-run validator:** any **time forfeit** OR any **L2→L1 demotion**
  (telemetry `level=1` when Level was 2) ⇒ run **invalid**, exit non-zero,
  report count + opening indices. Rerun from opening 1 nodes-only.
- The former 0.5% void-pair stop rule is **removed**.

## H5 build selection (A1-rev1)

- Candidates: **fit 1** at `ρ ∈ {1e-4, 1e-3}` (TUNING_PLAN v2.1 L133);
  deterministic, **no seed**.
- Compare on the **full validation split in f64**.
- **Tie** if `|ℓ(1e-4) − ℓ(1e-3)| / ℓ(1e-3) < 1e-3` → choose **`ρ=1e-3`**;
  else choose the **lower** loss.
- Any **T-a / T-b / T-c / T-sat** trip in fit 1 (either ρ) or fit 2 **blocks H5**
  until Project Lead names a build by amendment. **T-edge alone does not block.**
- Record `game_screened_builds_k`; if `k>1`, each confirmatory `α_i := α_i/k`.
- Fill `commit` + `param_hash` before the first H5 game.

## Opening partition (1-based `start=`)

Shuffle each source **once** with a recorded seed; **never edit** shuffled files.
Seeds and expected shuffled digests live in
[`tools/benchmark/harness/book_shuffle.lock.json`](../../tools/benchmark/harness/book_shuffle.lock.json);
regeneration must reproduce those SHA256s. Do **not** commit `.shuf` files.

| Book | SHA256 (source) | Shuffle seed | SHA256 (shuffled) | Use | `start` | rounds |
| --- | --- | ---: | --- | --- | ---: | ---: |
| `8moves_v3.pgn` | `5835239f…d17e` | `20261208` | `0a6876c6…2115` | H5 | 1 | `N≤34200` (refuse above → stop, report to PL) |
| same shuffle | | | | σ_pg | 34201 | 500 |
| `noob_3moves.epd` | `2011193b…3347` (150 932 pos) | `20261208` | `f3194cdd…4ab8` | A-vs-A′ | 1 | `≤20000` |
| same shuffle | | | | exploratory nElo [0,5] α=β=0.05 | 20001 | 28000 |

Assert `start + rounds − 1 ≤ slice_end` (harness refuses overflow). **fastchess 1.8.3 `start=` is 1-based**
(default 1; `start=0` rejected).

FEN-disjoint check (`board+stm+castling+ep`): 8moves terminal positions vs noob —
expected overlap **0** (`check-book-disjoint`).

## H5 truncation

Undecided at 20 000 rounds → **INCONCLUSIVE**. Report 98.75% CI **for information
only** (not a pass rule). Expected games ~8–40k.

## A-vs-A

| Check | Criterion |
| --- | --- |
| Determinism | All pairs in middle (½) pentanomial bin |
| A-vs-A′ | Diagnostic outside confirmatory family; ≥2 occupied bins, σ_pg>0, finite LLR |
| σ_pg | PL triggers after Evaluator sign-off (`measure-sigma-pg`) |
