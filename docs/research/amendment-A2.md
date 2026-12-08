# Amendment A2: A-vs-A′ perturbation (replaces audit §9.5 / §9.7 item 3 perturbation)

rev2: erratum to the true-order note and the gate's name and role wording (Project Lead ruling, 11:05 IST); procedure, threshold and results unchanged

Status: **Procedure written 2026-12-08 at about 10:29 IST, before any pre-check result or A′ game.**

**True order of events (m1):** (1) The procedure text in sections 1 to 8 was written to this file at about 10:29 IST and sent verbatim to the harness agent in the same instruction (visible in that agent's transcript) before it ran anything. (2) Commit `7b2d206` (10:29:33 IST) is the commit that ran the pre-check; the results were committed at `5c791b5` (10:30:51 IST). (3) The Results section and caveats were added at 10:31:26 IST, after the results. (4) Rev1 (gate scope, Δ allowlist) was added after Evaluator's 10:40 review. Pre-registration rests on the timing of steps 1 and 2. This file was not in git until rev1. Results section filled once by the single pre-check run, then sent to Evaluator before any A′ game. Ruling: Project Lead 10:26 IST.

## Why
Evaluator (124147f recheck): Param_chi 350 → 351 at T=0, L1 changed bestmove in 0/1,500 positions; 48/48 games identical to A-vs-A; 150/150 draws, 1 occupied bin, σ_pg = 0. The §9.5 "smallest UCI step" perturbation cannot pass the §9.5 criterion by construction.

## Unchanged
- §9.5 pass criterion (V31-6): ≥ 2 occupied pentanomial bins, σ_pg > 0, finite LLR. Diagnostic only, outside the confirmatory family (A1.6).
- A′ games: `noob_3moves.shuffled_SEED2.epd`, `start=1`, ≤ 20,000 rounds (A1.7). L1, T=0, nodes-only, no tc (A1.5).

## Pre-check procedure (run exactly once; no re-runs after any A′ game is seen)
1. **Positions:** the 1,500 positions at indices **48,001–49,500** (1-based) of the locked shuffled `noob_3moves.shuffled_SEED2.epd` (lock seed 20261208, SHA256 as in hashes.lock.json). These sit outside the A′ slice (1–20,000) and the exploratory slice (20,001–48,000) and never touch the H5 book. Record the SHA256 of the extracted 1,500-line list.
2. **Engines:** reference = v0.1 baseline params (`nabla bench 0` param_hash). Candidate = v0.1 with exactly one `Param_*` changed by +Δ integer milli (use −Δ only if +Δ exceeds the UCI max). Same binary, harness pin recorded.
3. **Search:** each position, each engine: `ucinewgame`, `position fen …`, `go nodes 1000000000` at Level 1, T=0. Record bestmove and the telemetry (`budget_exhausted` must be 0 for every search, or the pre-check is INVALID).
4. **Determinism control:** reference vs reference on the same 1,500 must give flip rate exactly 0; otherwise the pre-check is INVALID.
5. **Flip rate** f(Δ) = (# positions with differing bestmove) / 1,500, reported with a Wilson 95% CI.
6. **Step scan:** knob order starts at `Param_mu_n`, then the remaining *linear* knobs in `params.rs` declaration order (the list is recorded in the results before scanning). For each knob, evaluate Δ = 1, 2, 3, … in ascending integer milli until f(Δ) ≥ 2% or the UCI range is exhausted.
   - The first Δ with f(Δ) ≥ 2%: if f(Δ) ≤ 5%, **select (knob, Δ)** and stop.
   - If that first f(Δ) > 5% (the band was jumped over), or no Δ reaches 2%, the knob fails; move to the next knob.
   - If every linear knob fails: no A′ run; report to Project Lead.
   - Every evaluated (knob, Δ, f, CI) is logged, not only the winner.
7. **Pre-register** in the results below, before any A′ game: knob, Δ, sign, seed, position-list SHA256, f(Δ) with CI, full scan log path, harness commit, binary SHA, fastchess SHA. Then send A2 to Evaluator.
8. The A′ run then uses `--param <knob> --perturb-milli <Δ>`, with Δ taken from an allowlist read from the committed a2_result.json, and the harness `--min-move-diff-frac 0.02` gate.
9. **Move-diff gate scope (rev1/rev2):** the gate is an **active-perturbation check** on the **same 1,500 pre-check positions** (48,001–49,500). It confirms that the selected `Param_mu_n` +3 change is live on the build being run (catching a wrong binary, a dropped option or a hash mismatch). It is **NOT** evidence of sensitivity; the sensitivity evidence is the A′ game result under §9.5. The threshold stays at 0.02. A fresh-position variant is not used (a fresh 500-position sample was rejected: at f = 2.33% it would trip with about 27% probability for no reason connected to the diagnostic).

## Notes
- Interpretation: f is measured on 1,500 positions, so a true 3.5% has SE ≈ 0.47 pp; the band is a design target, not a test.
- A non-null A′ result is expected and is the point: it shows the harness can register a real difference. A′ says nothing about Elo of the tuned build.

## Results (filled once by the pre-check run, 2026-12-08 ~10:31 IST)
Source: `tools/benchmark/precheck/a2_result.json` and `a2_scan.csv` at commit `5c791b59ec3bfb881f0aba351a9f0709cf4f7c24` (pre-check executed at harness commit `7b2d206ff27ee541d16a0be461c6f985040aba9a`). Searches only; no games.

| Knob | Δ (milli) | Value | Flips / 1,500 | f | Wilson 95% CI | Outcome |
|---|---|---|---|---|---|---|
| Param_mu_n | +1 | 41 | 12 | 0.800% | [0.458%, 1.393%] | continue |
| Param_mu_n | +2 | 42 | 26 | 1.733% | [1.186%, 2.528%] | continue |
| Param_mu_n | **+3** | **43** | **35** | **2.333%** | **[1.682%, 3.228%]** | **SELECT** |

**Pre-registered for A′:** `--param Param_mu_n --perturb-milli 3` (sign +), `--min-move-diff-frac 0.02`.
- Determinism control (reference vs reference): f = 0.0.
- Reference param_hash `c3deee9880eb64dc`; binary SHA256 `b232d7fe…d398`; fastchess 1.8.3 (d7b47e8), SHA256 `091bf93d…b31f`.
- Positions: shuffled noob_3moves (SHA256 `f3194cdd…4ab8`, seed 20261208), indices 48,001–49,500; list SHA256 `b96398729e2b94fddf771eac7f85d29f81a00cc6bd375c7dea169b6567d17687`.
- Knob order (30 linear knobs, determination rule in a2_result.json): Param_mu_n first, then Param_m_n_mg … Param_delta_tempo. Only mu_n was scanned (3 steps).
- Caveats: the selected f is near the band's lower edge, and its CI extends below 2% (selection by point estimate, as registered). Per-search budget_exhausted = 0 is asserted by the procedure but not tabulated in a2_result.json; Evaluator to confirm from the log.
