# Nabla benchmark judging harness (v1, A1-rev1)

See [`docs/research/harness-registration.md`](../../docs/research/harness-registration.md)
and [`docs/research/amendment-A2.md`](../../docs/research/amendment-A2.md).

## Commands

| Experiment | Command |
| --- | --- |
| Unit tests | `python3 tools/benchmark/run_harness.py test-gsprt` |
| Registration | `python3 tools/benchmark/run_harness.py show-registration` |
| Shuffle books | `python3 tools/benchmark/run_harness.py shuffle-book --book all` (lock: `harness/book_shuffle.lock.json`; verifies expected SHA256; `.shuf` gitignored) |
| FEN disjoint check | `python3 tools/benchmark/run_harness.py check-book-disjoint` |
| Determinism | `python3 tools/benchmark/run_harness.py validate-determinism` |
| A-vs-A′ | `python3 tools/benchmark/run_harness.py validate-ava-prime --param Param_mu_n --perturb-milli 3 --min-move-diff-frac 0.02` (Amendment A2 allowlist only; gate on the same 1,500 pre-check positions) |
| σ_pg (PL-triggered) | `python3 tools/benchmark/run_harness.py measure-sigma-pg --tuned PATH/to/tuned.uci --expected-harness-sha $(git rev-parse HEAD)` |
| Recompute H5 p90 | `python3 tools/benchmark/run_harness.py recompute-h5-p90 --from-json benchmarks/harness/sigma_pg_L1.json` |
| H5 | `python3 tools/benchmark/run_harness.py run-h5 --tuned PATH/to/tuned.uci --expected-harness-sha $(git rev-parse HEAD)` |
| Exploratory nElo | `python3 tools/benchmark/run_harness.py run-exploratory-nelo --tuned PATH/to/tuned.uci` (noob `start=20001` `-rounds 28000`, nElo `[0,5]`, `α=β=0.05`; tuned vs baseline) |

`--tuned` is **required** for `measure-sigma-pg`, `run-h5`, and
`run-exploratory-nelo` (live Nabla `uci` Param_* catalog; integer milli only).
σ/H5 also require `--expected-harness-sha` matching `HEAD` and a clean tree:
untracked files under harness output / bench-bin / target may be ignored, but
any modified, staged, or deleted **tracked** file anywhere (including under
`benchmarks/harness/`) is dirty and refuses σ/H5. Regenerated book-disjoint
output goes to gitignored `benchmarks/harness/scratch/` (repo-relative paths).
Matches gate on fastchess version token exactly **1.8.3** (token end-anchored)
and the SHA256 pinned in `hashes.lock.json` (default on for exploratory and A′
too; only `validate-determinism` / unit inject may opt out).
`--allow-fastchess-sha-mismatch` is allowed only for exploratory / A′ / smoke
(recorded in the result); σ and H5 refuse it (exit 2).
A-vs-A′ requires `--param` and `--perturb-milli` matching the committed
`tools/benchmark/precheck/a2_result.json` selection exactly (not arbitrary Δ),
and `--min-move-diff-frac` (A2: `0.02`) gated on the same 1,500 pre-check
positions (48,001–49,500; `gate_role` labels it as a perturbation-active check,
not an independent replication). σ records the outside-slice move-diff fraction
but does **not** gate on it (PL 10:26); warns loudly if the fraction is 0.
Usable σ also requires `σ_pg > 0` and ≥2 occupied pentanomial bins.

## Primary (confirmatory + sigma)

```text
nodes=1000000000
```

No `tc=`. Any structural FAIL (budget_exhausted, seldepth, missing telemetry) or
post-run FAIL (time forfeit, L2→L1 demotion) ⇒ invalid run, non-zero exit.
Clock-only L2@10+0.1 = **27 160** nodes.
