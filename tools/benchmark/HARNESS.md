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
| A-vs-A′ | `python3 tools/benchmark/run_harness.py validate-ava-prime --param Param_mu_n --perturb-milli 3 --min-move-diff-frac 0.02 --expected-harness-sha $(git rev-parse HEAD)` (Amendment A2 allowlist only; active-perturbation check on the same 1,500 pre-check positions) |
| σ_pg (PL-triggered) | `python3 tools/benchmark/run_harness.py measure-sigma-pg --tuned PATH/to/tuned.uci --expected-harness-sha $(git rev-parse HEAD)` |
| Recompute H5 p90 | `python3 tools/benchmark/run_harness.py recompute-h5-p90 --from-json benchmarks/harness/runs/sigma_pg_L1.json` |
| H5 | `python3 tools/benchmark/run_harness.py run-h5 --tuned PATH/to/tuned.uci --expected-harness-sha $(git rev-parse HEAD)` |
| Exploratory nElo | `python3 tools/benchmark/run_harness.py run-exploratory-nelo --tuned PATH/to/tuned.uci` (noob `start=20001` `-rounds 28000`, nElo `[0,5]`, `α=β=0.05`; tuned vs baseline) |
| Finalize evidence | `python3 tools/benchmark/run_harness.py finalize-evidence --result-json PATH --repo REPO --run-id ID --branch-commit-sha SHA` |

## PGN evidence dual-write (phase 3+)

Registered phase-3+ PGN `.zst` files are dual-written: the store copy under
`…/nabla/pgn/` **and** a commit on the orphan branch `bench/evidence` (never
`main`, never a PR).

1. **Phase (a) — run.** After a verified store export, the harness stages a
   copy under `benchmarks/harness/artifacts/evidence_staging/`, records
   `evidence_status=PENDING`, `evidence_store_sha256`, and
   `evidence_relpath=evidence/<run_id>/<run_id>.pgn.zst` in the result JSON.
   Until finalized the run is **INVALID** (`evidence_pending_finalize`) and
   cannot count as a usable export.
2. **Cloud-agent commit + push.** From a checkout remoting the intended origin:
   `tools/benchmark/scripts/commit_evidence_to_branch.sh <run_id> <staging.pgn.zst>`
   creates/updates orphan `bench/evidence`, writes
   `evidence/<run_id>/<run_id>.pgn.zst`, CAS-updates the local ref after a
   blob read-back, then pushes **only**
   `<sha>:refs/heads/bench/evidence` (no `--force`, no `+` refspec). A
   non-fast-forward remote fails closed with JSON. Always emits JSON.
3. **Phase (b) — finalize.**
   `finalize-evidence --result-json … --repo … --run-id … --branch-commit-sha …`
   verifies the commit with `git rev-parse --verify <sha>^{commit}`, confirms
   it is an ancestor of local and remote `bench/evidence` (`ls-remote` +
   fetch + `merge-base --is-ancestor`), hashes the blob via `git cat-file`
   and re-hashes the store file, and requires all three to match the recorded
   sha. On success it recomputes `usable` from **all** remaining checks; if
   usable it writes `<stem>.json`, fsyncs, and unlinks `<stem>.INVALID.json`.
   `ok` is true only when `usable` is true.

Registered-store preflight also `mkdir -p`s the export dir and runs a
write/fsync/read-back/delete probe; failure refuses the run without mutating
prior usable JSON. Tests never probe the real registered path (lexical refuse
under `NABLA_HARNESS_TEST_MODE=1` set by conftest; fake mounts in tmp only).

## Output layout (N1)

Committed JSON under `benchmarks/harness/*.json` (for example
`ava_prime_L1.json`, `validate_ava_prime_L1.json`, `sigma_pg_L0.json`) are
**stand-ins / fixtures** only. Live A′/σ/H5/exploratory runs **must not**
rewrite them: that would dirty the worktree and the next σ/H5/A′ dirty-tree
check would refuse.

| Kind | Path | Tracked? |
| --- | --- | --- |
| Committed stand-ins | `benchmarks/harness/<tag>.json` | yes (leave alone) |
| Live run results | `benchmarks/harness/runs/<tag>.json` or `.INVALID.json` | no (gitignored) |
| Per-run artifacts (pgn/log/…) | `benchmarks/harness/artifacts/<tag>/` | no (gitignored) |
| Superseded prior outcomes | `…/<tag>.superseded-<timestamp>.json` | no (gitignored) |

Supersession is **order-aware and symmetric** (`finalize_run_outcome`): a success
moves an older INVALID aside; an INVALID moves an older success aside. Nothing
is deleted. Writers refuse to modify a git-tracked path.

`--tuned` is **required** for `measure-sigma-pg`, `run-h5`, and
`run-exploratory-nelo` (live Nabla `uci` Param_* catalog; integer milli only).
σ/H5/A′ also require `--expected-harness-sha` matching `HEAD` and a clean tree:
untracked files under harness output / bench-bin / target may be ignored, but
any modified, staged, or deleted **tracked** file anywhere (including under
`benchmarks/harness/`) is dirty and refuses σ/H5/A′. Regenerated book-disjoint
output goes to gitignored `benchmarks/harness/scratch/` (repo-relative paths).
Matches gate on fastchess version token exactly **1.8.3** (token end-anchored)
and the SHA256 pinned in `hashes.lock.json` (default on for exploratory and A′
too; only `validate-determinism` / unit inject may opt out).
`--allow-fastchess-sha-mismatch` is allowed only for exploratory / smoke
(recorded in the result); σ, H5, and A′ refuse it (fail closed; no CLI flag).
A-vs-A′ requires `--param` and `--perturb-milli` matching the committed
`tools/benchmark/precheck/a2_result.json` selection exactly (not arbitrary Δ),
and `--min-move-diff-frac` (A2: `0.02`) gated on the same 1,500 pre-check
positions (48,001–49,500). That gate is an **active-perturbation check**: it
confirms the `Param_mu_n` +3 change is live on the pre-check positions; it is
**NOT** evidence of sensitivity — sensitivity evidence is the A′ game result
under §9.5. σ records the outside-slice move-diff fraction but does **not**
gate on it (PL 10:26); warns loudly if the fraction is 0.
Usable σ also requires `σ_pg > 0` and ≥2 occupied pentanomial bins (checked
before any usable JSON is written; an INVALID σ supersedes older usable files
under `runs/` and `artifacts/sigma_pg_L1/`).

A′ sets `replay_min_positions=1000` (per engine). Unique logged positions scale
with rounds; Evaluator measured 240 unique at `--rounds 4` (≈60/round), so the
minimum A′ round count for the replay budget check is **17**
(`ceil(1000/60)`). A shorter run fails structurally by design.

## SPRT verdict (S1)

fastchess 1.8.3 uses an ITP-approximate LLR (error ≈ 6×10⁻⁴) and prints LLR to
**2 decimal places**. The harness recomputes the exact LLR and resolves as follows:

| Situation | Verdict |
| --- | --- |
| NaN or ±inf LLR from fastchess **or** exact recompute | **INVALID** (`sprt_llr_nonfinite_error`; every SPRT mode; checked before the cap branch). **σ exemption** applies only when `label=sigma_pg`, `confirmatory=False`, `elo0/elo1=∓1000`, and the LLR is non-finite. The exact harness LLR at elo ±1000 is always NaN, so σ-shaped runs always take this exemption and skip SPRT gates (acceptable for σ only). The `sigma_pg` label is refused inside confirmatory/H5. |
| ΔLLR beyond tolerance | **INVALID** (`sprt_delta_llr_error`; every path, including at the cap). |
| Stop-vs-exact-LLR disagreement (check b) | **INVALID** (`sprt_stop_vs_exact_error`; every path, including at the cap). |
| Any fastchess SPRT stop line at/past the round cap | **INVALID** (`sprt_stop_at_cap_error`). `roundrobin.cpp:152` can fire on the final game; registered rule treats stop-at-cap as INVALID conservatively. |
| Round cap reached (finite LLR, no stop) | Exact LLR vs bounds only: above upper → H1, below lower → H0, else **inconclusive**. |
| Before cap, fastchess `SPRT (…) completed - H0/H1 was accepted` | Follow that stop, unless exact LLR disagrees beyond tolerance → **INVALID**. |
| Conflicting H0 and H1 stop lines | **INVALID**. |
| Continue before the cap, no stop | **ERROR/INVALID**. |

**Disagreement tolerance** (documented, not a free parameter):

```text
tol = ½ × 10^(−2)  +  6×10⁻⁴  =  0.005 + 0.0006  =  0.0056
```

(half a unit in the last printed decimal place, plus the ~6e-4 ITP error).

Stop-line parser matches only fastchess's own output lines of the form
`SPRT ([elo0, elo1]) completed - H0|H1 was accepted` — never engine UCI /
`info string` text. Evidence under `tools/benchmark/smoke/sprt_cap_evidence/`
(pinned binary SHA `091bf93d…b31f`, each log with `.cmd.txt` / `.meta.json` /
`.epd` / `stdout_sha256`). `*.stdout.txt` files are **byte-exact raw**
fastchess output — never edit or overwrite them; add a separate
`*.filtered.txt` if a cleaned view is needed. Finite mid-band: no stop at the
cap. Live early-stop log (`sprt_stop_early.stdout.txt`) carries a real
`SPRT ([0.00, 50.00]) completed - H0 was accepted` line.

fastchess may warn that Nabla has no `Threads`/`Hash` UCI options; Nabla does
not advertise them (confirmed via `uci`). The harness injects
`option.Threads=1` / `option.Hash=16` only for Stockfish baselines
(`harness/config.py`), so those settings are **no-ops for Nabla**.

`recompute-h5-p90 --from-json` accepts only the canonical live name
`sigma_pg_L1.json` under the resolved `RUN_DIR` or `artifacts/sigma_pg_L1/`;
refuses other directories, `*.superseded-*`, INVALID / stand-in / tracked-stale
inputs, and any other name (N-R; non-zero exit).

**A3.2 H5 rounds from σ_pg** (P-10 L1 anchor σ=0.5025 → 19,826 p90 rounds):
`corrected_p90_rounds = 19826·(σ/0.5025)²`, then
`rounds = min(34200, max(20000, ceil(1.10·corrected)))`. Stop/report if
`σ≥0.65` or `corrected>34200`. Output reports `corrected_p90_rounds` and
`margined_rounds` beside the anchor constants.

## Primary (confirmatory + sigma)

```text
nodes=1000000000
```

No `tc=`. Any structural FAIL (budget_exhausted, seldepth, missing telemetry) or
post-run FAIL (time forfeit, L2→L1 demotion) ⇒ invalid run, non-zero exit.
Clock-only L2@10+0.1 = **27 160** nodes.
