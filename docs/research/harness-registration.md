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
- **Post-run / structural abort (every mode including sigma):** any **time
  forfeit**, **L2→L1 demotion**, **budget_exhausted>0**, **seldepth beyond
  Level limit**, **missing telemetry**, engine **`info string error`**, or
  **tuned `param_hash` == baseline** ⇒ run **invalid**, exit non-zero, write
  only `*.INVALID.json` (prior usable `<tag>.json` is superseded). Rerun from
  opening 1 nodes-only.
- **L2→L1 demotion** is detected only when the match `expected_level == 2`.
  At Level 1 (H5 / σ_pg default) the demotion gate **cannot fire**: telemetry
  `level=1` is the expected Level, not a fallback.
- Replay audit for sigma and H5: ≥1 000 positions **per engine** (baseline and
  tuned), `go nodes 1e9`, all `budget_exhausted==false`.
- Tuned files (`--tuned`) must list exact `Param_*` names from Nabla's `uci`
  catalog with integer milli-units inside min/max; no silent drops / auto-prefix.
- The former 0.5% void-pair stop rule is **removed**.

## A1.1 — H5 confirmatory SPRT

| Field | Value |
| --- | --- |
| Model | logistic Elo |
| Bounds | `[0, 10]` |
| α | `0.00625` (= `ALPHA_I` = `0.05/8`; then `/k` if `k>1` builds screened) |
| β | `0.05` |
| Level | 1 |
| Temperature | 0 |
| Track | nodes-only `nodes=1e9` |
| Book slice | `8moves_v3.pgn.shuf` `start=1`, `N≤34200` |
| Truncation | undecided @ 20 000 rounds → **INCONCLUSIVE**; 98.75% CI info-only |
| Tuned build | **required** CLI `--tuned` (path to `tuned.uci` / params JSON); no default |

## A1.3 — σ_pg

- Measure at **Temperature=0**, **Level 1**, nodes-only, on the once-shuffled
  8moves book: `start=34201`, `rounds=500` (openings **34 201–34 700** are
  excluded from H5 by index).
- Require **≥500** pairs.
- Engines: **baseline vs REQUIRED tuned** (`--tuned`); no `--perturb-milli`
  stand-in.
- Record in the sigma JSON: both builds' `param_hash`, binary SHA256, harness
  commit SHA, book shuffled SHA, slice.
- After σ_pg (PL A3.2): `corrected_p90_rounds = 19826·(σ/0.5025)²` (P-10 L1
  anchor), then `rounds = min(34200, max(20000, ceil(1.10·corrected)))`,
  **never lower**. **Stop and report to Project Lead** if `σ_pg ≥ 0.65` or
  `corrected_p90_rounds > 34200`.

## A1.6 — Multiplicity

Bonferroni over the **8-hypothesis** confirmatory family (H1–H7, H9):

```text
ALPHA_I = 0.05 / 8 = 0.00625
```

- Each sequential/TOST test (**H2, H3, H5, H7**) uses `α_i = ALPHA_I`
  (then `α_i := α_i / k` if `k>1` game-screened builds).
- **H2** is **one** intersection test across Levels 0 and 1 (single family slot).
- **A-vs-A′** is a diagnostic **outside** the confirmatory family.
- Do **not** use a `/4` “sequential family” alpha.

## H5 build selection (A1-rev1)

- Candidates: **fit 1** at `ρ ∈ {1e-4, 1e-3}` (TUNING_PLAN v2.1 L133);
  deterministic, **no seed**.
- Compare on the **full validation split in f64**.
- **Tie** if `|ℓ(1e-4) − ℓ(1e-3)| / ℓ(1e-3) < 1e-3` → choose **`ρ=1e-3`**;
  else choose the **lower** loss.
- Any **T-a / T-b / T-c / T-sat** trip in fit 1 (either ρ) or fit 2 **blocks H5**
  until Project Lead names a build by amendment. **T-edge alone does not block.**
- `f1_or_tsat_trip_blocks_h5` **defaults true**; H5 stays blocked unless
  `pl_clearance_amendment` records Project Lead clearance.
- Record `game_screened_builds_k`; if `k>1`, each confirmatory `α_i := α_i/k`.
- Fill `commit` + `param_hash` + `tuned_uci_path` before the first H5 game.

## Opening partition (1-based `start=`)

Shuffle each source **once** with a recorded seed; **never edit** shuffled files.
Seeds and expected shuffled digests live in
[`tools/benchmark/harness/book_shuffle.lock.json`](../../tools/benchmark/harness/book_shuffle.lock.json);
regeneration must reproduce those SHA256s. Do **not** commit `.shuf` files.
The lock assumes **text-mode** reads (universal newlines) and LF writes: a CRLF
source still yields the locked LF shuffled digest.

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
| σ_pg | PL triggers after Evaluator sign-off (`measure-sigma-pg --tuned …`) |

Committed `sigma_pg_L0.json` / A-vs-A′ outputs that used perturb stand-ins are
marked `stand_in: true`, `not_for_N: true` and must not feed N planning.
