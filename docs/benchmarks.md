# Nabla benchmarking methodology

**Status: DRAFT v0.1-numbers; ground truth is audit v3.3 with Amendment A1-rev1 (08:52 IST); later rulings are in Amendment A2, Amendment A3 and its errata 1–3, and `stats-provenance.md` (audit v3.3 changelog V33-15, V33-24, V33-28, V33-29).** This document describes how every published Nabla benchmark number was produced, so that a reader can reproduce it and judge it. It reports the v0.1 results (hand-set default coefficients) and reserves marked slots for the tuned-versus-baseline results, which are not yet available (§9).

Nothing here is a claim that Nabla is strong in absolute terms. Every comparison is reported as an Elo difference with its 95% confidence interval (CI); a result is called significant only when the interval excludes 0 (or, for sequential tests, when the pre-registered test accepts).

## How to read this document

- Every number is followed by a citation in parentheses.
- Citation keys:
  - `audit v3.3 §x` = `bench/benchmark-audit-v3.3.md`. This is the ground truth where sources disagree; it contains the pre-registration **Amendment A1-rev1** (2026-12-08 08:52 IST), which supersedes Amendment A1 of 08:45 IST. `audit v2 …` and `audit v1 …` are the earlier audits. v3.3 incorporates their §§0–8 text by reference ("Sections 0–8 … carried over", "Precise answers … unchanged from v2").
  - `amendment A2 §x` = `bench/amendment-A2.md` (Amendment A2 rev2; A2 rev1 is committed in the repository at `docs/research/amendment-A2.md`, audit v3.3 changelog V33-17).
  - `amendment A2 erratum 1` = `bench/amendment-A2-erratum1.md` (claim-scope correction to A2 §9 item 9; no procedure change).
  - `amendment A3.x` = `bench/amendment-A3.md`; `amendment A3 erratum 1–3` = `bench/amendment-A3-erratum1.md`, `-erratum2.md`, `-erratum3.md` (local working documents, recorded in audit v3.3 changelog V33-24 and V33-28).
  - `stats-provenance P-n` = `bench/stats-provenance.md`, section P-n (local working document, signed off in audit v3.3 changelog V33-29).
  - `brief §x` = `NABLA_BRIEF.md`.
  - `repo <path> @ <short SHA>` = a file in the GitHub repository at that commit. Short SHAs: `main` = `dae48eb`. The judging harness is on the **unmerged** branch `cursor/bench-harness-v1-158b`; harness SHA: TBD, pinned in the audit (see §2.2). Harness statements in this document describe the harness as recorded in the audit unless stated otherwise.
- `[[REPO: …]]` marks a repository fact that has not yet been supplied. `[[PENDING: …]]` marks a result that does not exist yet. Both must be filled or removed before publication.
- The audit files (`bench/benchmark-audit-*.md`) are project working documents. The canonical A1-rev1 text exists only in the local `bench/benchmark-audit-v3.3.md`, not in the repository (see §7.4).

## 0. Two harnesses: which produced which numbers

Two separate match harnesses exist. They must not be confused.

| | **v0.1 suite** (produced every published v0.1 number) | **Judging harness** (will produce the tuned-vs-baseline numbers) |
| --- | --- | --- |
| Where | `tools/benchmark/run_suite.py`, on `main` (repo `tools/benchmark/run_suite.py` @ dae48eb) | `tools/benchmark/harness/*`, `tools/benchmark/HARNESS.md`, **only** on the unmerged branch `cursor/bench-harness-v1-158b` |
| Concurrency | `CONCURRENCY = 3` default; `c=2` for every pairing that includes a Stockfish engine (repo `run_suite.py` @ dae48eb; audit v3.3 §2 "Concurrency footnote") | `CONCURRENCY = 2` (repo `tools/benchmark/harness/config.py` @ the pinned harness commit) |
| Base seed | `20261121` (repo `run_suite.py` @ dae48eb; brief §6 "Published suite conditions") | `20261208`, also the book-shuffle seed (repo `harness/config.py` @ the pinned harness commit) |
| Platform | Windows. The manifest records `win32 (nt)` and the CPU string `Intel64 Family 6 Model 158 Stepping 9`; the name "Intel i7-7700HQ" comes from the brief (brief §6 "Published suite conditions") | Linux (`provision_linux.py`) (repo `tools/benchmark/HARNESS.md` @ the pinned harness commit) |
| Sequential test | none: no `-sprt` in the suite (audit v1 §4; repo `run_suite.py` @ dae48eb) | fastchess `-sprt`, pentanomial GSPRT (repo `harness/match.py` @ the pinned harness commit) |
| Results location | `benchmarks/results/{manifest,exp0…exp8}.json` (brief §6 "Harness") | not yet produced (§9) |

The commit recorded for the v0.1 results is `4b32220ce634c48c9d25bfadd22a066dbfd77a47` (repo `benchmarks/results/manifest.json` @ dae48eb; audit v1 header). **This identifies the engine source only.** `tools/benchmark/run_suite.py` and `tools/baselines/` do not exist at that commit; both first appear in `8f6991e`, shortly after the manifest was written. The recorded commit therefore does not identify the harness or the AB-PeSTO, Material-1ply and Random opponents, and the cleanliness of the working tree is not recorded. `Cargo.lock` changed after `4b32220`, so dependency versions may differ. The audits inspected code HEAD `dae48eb5c862bf77e17e297e9a24b1343dd13b4c` (audit v3.3 header). The audit found that `git log 4b32220..HEAD -- crates/nabla-core crates/nabla-uci` was empty in its clone, so core and UCI code were likely unchanged since the measured build; the audit says this is not a substitute for pinned binaries and raw PGNs (audit v1 §6.3).

## 1. What is measured

### 1.1 The three levels

Nabla chooses a move by scoring every root move with an energy function `E` and picking the one that lowers the mover's potential the most. The three levels differ only in how far they look past the root move. Every root move is scored with a full window, there is no iterative deepening, and there is no transposition table (brief §5 "Shared mechanics"; repo `docs/design/03-move-selection.md` @ dae48eb, positioning statement).

| Level | Name | Search after the root move | Nominal plies | Max ply from root | Quiescence |
| --- | --- | --- | ---: | ---: | --- |
| 0 | Field descent | Static evaluation of the child. If the child is a check, one ply over all evasions with static leaves; no further check extension. No pruning beyond terminal and draw detection. | 1 (+1 if check) | 2 | no |
| 1 | Quiescent descent | Capture-only quiescence after the root move. Stand-pat with `β1=0`. Moves are captures with SEE ≥ 0 plus queen promotions; in check, all evasions and no stand-pat. Delta pruning, with exceptions for promotions, checking captures, last-piece captures and pawn captures in pure pawn endings. Quiet moves beyond the root are never searched. | 1 | 32 | yes |
| 2 | Reply-aware descent | Exact maximum over **all** replies; each reply is resolved by the same capture quiescence. Alpha-beta is used only inside each reply's quiescence, so the maximum over replies stays exact. | 2 | 32 | yes |

(brief §5 "Level 0", "Level 1", "Level 2" and the summary table; repo `crates/nabla-core/src/select.rs` @ dae48eb)

Search constants: `Q_MAX_PLY` = 16 (capture quiescence) and `Q_HARD_PLY` = 32 (also stops check cascades); draw contempt `±0.15` (brief §5 "Shared mechanics"; repo `docs/design/03-move-selection.md` §8 @ dae48eb). These are code constants, not tunable parameters.

Other facts that matter for reading results:

- **Move choice at `Temperature=0`** is the argmax of the root scores; ties are broken by UCI move lexicographic order. At `τ>0` it samples from a Boltzmann distribution with a counter-based random generator keyed by `(seed, game, hash, ply)` (brief §5 "Shared mechanics"). Strength matches in the v0.1 suite use `Temperature=0`; the Exp 0 gate uses `Temperature=30` with distinct seeds (audit v1 §2.1 and §2.2).
- **Node budget in the UCI front end.** `go nodes N` takes precedence over the clock. With only a clock, the node limit is `(min(time/30 + inc·3/4, time/5) − overhead_ms) × 70`, with `overhead_ms = 20` and 70 nodes per millisecond. At 10 s + 0.1 s this is 27,160 nodes for the first move of a game (later moves have different clocks) (audit v3.3 §9.1 "Clock-only hazard"). When the budget runs out, unsearched root moves keep their Level 0 scores (brief §5 "Shared mechanics"; repo `select.rs` @ dae48eb). When `my_time` is below 100 ms, Level 2 is demoted to Level 1 (audit v3.3 §9.1 item 6).
- **What the hard rule forbids.** No change may gain Elo by searching deeper or wider than Levels 0/1/2 already allow: no added search depth, no extension of quiescence beyond `Q_MAX_PLY`/`Q_HARD_PLY`, no added pruning, no change to SEE or search shape. Tuning changes `Param_*` coefficients only (PROJECT.md "Thesis"; audit v3.3 §9.1 "Hard rule").
- **Coefficients.** There are 57 `Param_*` options (brief, Appendix B check; audit v3.3 §5–6). All v0.1 numbers use the hand-set defaults, whose parameter hash is `c3deee9880eb64dc` (brief §6 "Published suite conditions"; repo `README.md` @ dae48eb). Nabla exposes no `Threads` or `Hash` UCI option (audit v3.3 §5–6).

### 1.2 The published experiments

| ID | What it measures | Games or positions | TC | Book |
| --- | --- | ---: | --- | --- |
| Exp 0 | UCI compliance and self-play stability gate | 600 self-play games | 4+0.04 | `noob_3moves.epd` |
| Exp 1 | Probe: abort if Stockfish is too slow | 40 games | 10+0.1 | `8moves_v3.pgn` |
| Exp 2 | Anchored Ordo pool (29 pairings) and head-to-heads | 4,780 pool games | 10+0.1 | `8moves_v3.pgn`, `-repeat` |
| Exp 2 (book check) | **2 of the 29** pool pairings (L2 vs L1 and L2 vs Maia-1500; 200 games each) on a second book, at a different TC | 400 games | 30+0.3, `c=1` | `noob_3moves.epd` |
| Exp 3 | Energy-term ablations at L0 and L1 (16 variants × 200) | 3,200 games | 30+0.3, `c=1` | `8moves_v3.pgn` |
| Exp 4 | Temperature sweep vs `T=0` L2 (100 games per `τ`) | 500 games | 30+0.3, `c=1` | `8moves_v3.pgn` |
| Exp 5 | WAC-300 and BK-24 tactics | 324 positions | `go movetime 5000` (Maia: `go nodes 1`) | — |
| Exp 6 | KQK/KRK/KPK conversion vs Stockfish depth 8 | 2,400 games | 50-move limit | — |
| Exp 7 | Static evaluation vs Stockfish depth 10 | 2,000 quiet positions | — | from Exp 2 |
| Exp 8 | Latency, nodes per second, native/WASM parity | 5-run medians | — | 16 bench FENs |

(brief §6 "Time controls / openings / game counts"; audit v1 §1, §2.2, §2.3, §2.5–§2.10)

Game accounting: 600 (gate) + 40 (probe) + 4,780 (pool) + 400 (book check) + 3,200 (ablations) + 500 (temp) = **9,520** fastchess games; plus 2,400 endgame games = **11,920** (audit v1 §1; brief §6). The 580 Stockfish-anchor games are part of the 4,780, not additional (audit v2 "Precise answers (c)"; audit v1 §2.4 ladder table, where the Played column is twice the game count).

**Book check results.** Both the book and the time control changed (8moves at 10+0.1 versus `noob_3moves` at 30+0.3), so this is not a clean test of the book alone (repo `benchmarks/results/exp2_elo_pool.json` `book_robustness` @ dae48eb):

| Pairing | `8moves_v3`, 10+0.1 | `noob_3moves`, 30+0.3 |
| --- | --- | --- |
| L2 vs L1 | +372.25 [307.52, 464.63] | +418.46 [354.42, 511.66] (178–11–11) |
| L2 vs Maia-1500 | +193.17 [149.49, 243.25] | +159.78 [115.56, 209.49] (121–35–44) |

## 2. Harness

### 2.1 v0.1 suite (`run_suite.py`)

Settings below are those of the suite as run to produce the published numbers.

| Item | Setting | Source |
| --- | --- | --- |
| Match runner | fastchess, two `-engine` blocks, one result per pairing | audit v1 §2.1; repo `run_suite.py` @ dae48eb |
| Colour reversal | `-repeat`: each opening is played with both colours, so a "round" is a game pair | audit v1 §2.1; repo `run_suite.py` @ dae48eb |
| Opening order | `order=random` with `-srand <seed>` | repo `run_suite.py` @ dae48eb |
| Output | `-pgnout file=<path> append=false nodes=true` | repo `run_suite.py` @ dae48eb |
| Adjudication | none; a non-`normal` termination aborts the match | audit v1 §2.1; brief §6 |
| Concurrency | 3 by default; 2 for every Stockfish pairing; 1 for Exp 3, Exp 4 and the book check | audit v3.3 §2 "Concurrency footnote"; audit v1 §2.1, §2.5, §2.6 |
| Seed | base 20261121 plus per-match offsets | audit v1 §2.1 |
| Nabla options | `Level`, `Temperature=0` in strength matches | audit v1 §2.1 |
| Environment | `OMP_NUM_THREADS=1`, `MKL_NUM_THREADS=1` | audit v1 §2.1 |
| Hardware | Windows; manifest CPU string `Intel64 Family 6 Model 158 Stepping 9`, named "Intel i7-7700HQ, 4 cores, 2.8 GHz" in the audit and brief | audit v1 §2.1; brief §6 |
| Software | `rustc 1.100.0`; fastchess 1.8.3 (alpha build, commit `d7b47e8`); Stockfish 19, all listed in the v0.1 manifest. lc0 0.32.1 with Maia nets and Ordo v1.0 are stated in the brief; the v0.1 manifest `tools` lists only rustc, fastchess and Stockfish | brief §6 "Published suite conditions" |

Fragments of the fastchess command as built by the suite (repo `run_suite.py` `run_fastchess` @ dae48eb):

```text
-openings file={book} format={fmt} order=random
-srand {seed}
-rounds {rounds}
-repeat
-concurrency {concurrency}
-pgnout file={pgn_path} append=false nodes=true
```

No logged command line of the v0.1 suite exists. The engine blocks can be reconstructed from the source: `engine_spec` (`run_suite.py` L146–L168) plus `run_fastchess` (L269–L281). Nabla receives `Level` and `Temperature=0` with `tc=`; Stockfish additionally receives `UCI_LimitStrength`, `UCI_Elo`, `Threads=1` and `Move Overhead=100`; Maia receives `WeightsFile`, `Threads=1` and `nodes=1` (`run_suite.py` @ dae48eb).

**Rounds per pairing.** The Exp 2 pool has 29 fixed pairings; rounds per pairing are 30, 50 or 100 (20 pairings at 100, 6 at 50, 3 at 30), so games are twice that (audit v1 §2.4).

**Clock and node limits in the v0.1 pool.** The suite sets `tc=` only. It sets no `nodes=` for Nabla or Stockfish; Maia is run with `nodes=1` (repo `tools/benchmark/run_suite.py` @ dae48eb). Nabla was therefore limited by the clock-derived node budget of §1.1 (27,160 nodes for the first move of a game; the budget depends on the remaining clock). **How often this clock-derived budget bound in the v0.1 games was never measured.** The PGNs are gitignored, fastchess PGNs do not store the `info string node budget reached` line, and the JSON stores only per-match mean and median nodes and milliseconds (audit v3.3 §9.1 item 3).

**Opening book.** `8moves_v3.pgn`, 34,700 openings (audit v1 §2.4), SHA256 `5835239f88cc2c7511b177c32392a69f3ede21819cf0616f80a7f907cd21d17e`. Robustness book: `noob_3moves.epd`, SHA256 `2011193b4854e9a8cfdc05312ca2dbaffa6ceae3abbdee20e2ead2a18a603347` (audit v3.3 §3). Openings are sampled with replacement across rounds, although the protocol text says "without replacement"; the audit lists this as a mismatch (audit v1 §2.4 and §7 item 27). Whether fastchess's `order=random` samples with or without replacement has not been independently confirmed.

**Exp 0 gate.** `fastchess --compliance` must report 40 passed steps; 200 games per level, 600 in total, at 4+0.04 with `c=3` on `noob_3moves.epd`, `Temperature=30`, seeds 1 versus 2. The protocol asks for 1,000 self-play games per level (audit v1 §2.2).

**Exclusion.** One pairing, `exp2_29` (AB-PeSTO-2 vs SF-1500), was removed after time forfeits. The "0 forfeits" claim holds only with that exclusion (audit v1 §2.4 and §7 item 16; brief §6 weakness 5). The project's benchmark report records 4–9 forfeits (2.9 s stalls on 2,400-node moves) and about 43% external CPU load on the Windows host (repo `docs/research/benchmark-report.md` @ dae48eb). The score of the excluded match is not recorded anywhere.

**Pool connectivity.** The Nabla levels form a clique. SF anchors connect mainly through Nabla-L2 and Maia-1500/1900. AB-PeSTO-2 has no direct Stockfish edge after the exclusion. SF-1900 has only 60 games, all against Maia-1900 (audit v1 §2.4).

### 2.2 Judging harness (`cursor/bench-harness-v1-158b`)

This harness is not on `main`; it is on the unmerged branch `cursor/bench-harness-v1-158b`. It will produce the tuned-versus-baseline numbers.

**Pin.** harness SHA: TBD, pinned in the audit. H5 will run on a later commit that does not exist yet. The earlier pins in the audit were `ede334b` (V33-9), `3c8ffbf` (V33-10), `d2a3adc` (V33-11), `124147f` (V33-13), `5c791b5` (V33-16), `75057eb` (V33-17), `0bfbbe2` (V33-18), `c4da661` (V33-19), `a87abd8` (V33-20), `ec0e78d` (V33-22) and `2f43f56` (V33-25), the current audit pin, which is cleared only for σ. The gates and the field list below describe the harness as recorded in the audit; later rows changed some behaviour (the verdict rule, audit v3.3 changelog V33-20 and V33-22; the σ fixes and the A3.2 rule, audit v3.3 changelog V33-25). They will be re-checked against the H5 commit before publication. "At the pinned harness commit" in this document means at the H5 commit, to be re-verified. Status: the σ run was cleared at `2f43f56`, the σ-run commit, from stand-in tests only (a stand-in for fastchess was used); harness findings F1–F4 are open; and a committed harness test of the P-10 L0/L2 p90 computation is a hard gate before H5 (audit v3.3 changelog V33-25, V33-29). Planned pre-H5 gate (open, not in force at the σ-run commit `2f43f56`): from phase 3 on, every run's PGN zst (the σ run, H5, re-ladders) is exported to the studio store with its sha256 and size recorded in the result JSON, whatever the file size (audit v3.3 changelog V33-32, V33-33, V33-34). The output file names (`<tag>.json`, `<tag>.INVALID.json`, `<tag>.moves.jsonl`, `<tag>.llr.jsonl`) are unchanged since `ede334b`. The result JSON gained two top-level fields after `ede334b`: `expected_hashes_by_engine` and `inject_used`. Inside the `fastchess` object, the gate now also records `fastchess_version_token`, `fastchess_sha256`, `fastchess_sha256_expected`, `fastchess_sha256_ok`, `fastchess_sha_mismatch_override`, `fastchess_path` and `fastchess_required`. The top-level fields at the pinned harness commit are `tag`, `usable`, `not_for_N`, `track`, `label`, `confirmatory`, `engine_a`, `engine_b`, `engine_a_options`, `engine_b_options`, `level`, `tc`, `nodes`, `nodes_only`, `book`, `opening_start_1based`, `slice_end`, `book_sha256`, `book_positions`, `opening_order`, `seed`, `rounds`, `games_per_round`, `threads`, `hash_mb`, `concurrency`, `adjudication`, `binary_sha256`, `param_hash`, `param_hash_by_engine`, `expected_hashes_by_engine`, `fastchess_version`, `fastchess`, `wall_s`, `cmd`, `inject_used`, `gsprt`, `pgn`, `log`, `moves_log`, `telemetry_moves`, `budget_exhausted_moves`, `structural`, `replay`, `post_run_validator` and `llr_log` (repo `tools/benchmark/harness/match.py` `run_match` @ the pinned harness commit, compared with `ede334b`). At the pinned harness commit:

- the tuned file is validated against the engine's `Param_*` list (case-exact names from the engine's `uci` output), using integer milli values within range;
- any engine `info string error` invalidates the run;
- a run in which the tuned and baseline `param_hash` are identical is invalid (the divergence check is on by default);
- A-vs-A′ requires both `--param` and `--perturb-milli`. At `124147f` it required exactly a 1-milli change (|Δ| = 1). Under Amendment A2, `--param` and `--perturb-milli` must match the selection committed in `a2_result.json` (`Param_mu_n`, +3 milli), and `validate-ava-prime` also requires `--min-move-diff-frac` (A2 registers 0.02) (audit v3.3 changelog V33-15, V33-17) At the pinned harness commit, A′ also requires `--expected-harness-sha` and a clean tree, the SHA256 of `a2_result.json` is pinned (`c3fab4aa…7023`), and the fastchess SHA-mismatch flag is removed (audit v3.3 changelog V33-18).
- σ and H5 enforce the expected `param_hash` of each engine: each engine's telemetry `param_hash` must equal the value declared for it in `expected_hashes_by_engine` (the baseline for the baseline engine; the tuned `param_hash` from `h5_build.json` for the H5 tuned engine), otherwise the run is invalid. For H5, the `param_hash` computed from the `--tuned` file must also equal the `h5_build.json` value before the run starts;
- the σ spread check (σ_pg > 0 and at least 2 occupied pentanomial bins) runs before any usable σ JSON is written; a failing run writes `sigma_pg_L1.INVALID.json`, and `recompute-h5-p90` refuses files without `sigma_pg` (audit v3.3 changelog V33-16, V33-18);
- σ (`measure-sigma-pg`) refuses `--level` other than 1 (exit 2; A1.3: the σ sample is at Level 1);
- σ and H5 require `--expected-harness-sha <git SHA>`, which must equal `git rev-parse HEAD`, and a clean tree. Any modified, staged or deleted tracked file counts as dirty; only untracked files under `benchmarks/harness/`, `tools/bench-bin/` and `target/` are ignored;
- σ and H5 require fastchess exactly 1.8.3: the version token in the `fastchess --version` line must be `1.8.3`, and the binary SHA256 must equal the value pinned in `hashes.lock.json` (`091bf93dcf08e15d14b77bc2374d0a423982b32200e8add69f17bace3a34b31f`). The gate is on by default; only `validate-determinism` opts out. At `124147f`, a SHA256 mismatch could be overridden only with the recorded option `--allow-fastchess-sha-mismatch`. From `5c791b5` on, σ and H5 refuse that option; at the pinned harness commit the option is removed from σ, H5 and A′ (audit v3.3 changelog V33-16, V33-18).

(audit v3.3 changelog V33-10, V33-11, V33-13; repo `tools/benchmark/run_harness.py`, `tools/benchmark/harness/config.py`, `tools/benchmark/harness/match.py`, `tools/benchmark/hashes.lock.json` @ the pinned harness commit)

Its registered constants at the pinned harness commit (repo `tools/benchmark/harness/config.py`, `registration.py` @ the pinned harness commit):

```text
PRIMARY_TC = None            # nodes-only track (PRIMARY_TRACK = "primary_nodes")
PRIMARY_NODES = 1_000_000_000
THREADS = 1
HASH_MB = 16
CONCURRENCY = 2
adjudication = none
BASE_SEED = BOOK_SHUFFLE_SEED = 20261208
book: 8moves_v3.pgn -> 8moves_v3.pgn.shuf (seeded shuffle)
H5: elo_model logistic, elo0 0.0, elo1 10.0, alpha 0.00625, beta 0.05,
    level 1, temperature 0, rounds 20000, max_games 40000 (default),
    opening_order sequential
```

fastchess command assembled by `harness/match.py` (repo `tools/benchmark/harness/match.py` @ the pinned harness commit; it also passes `start={opening_start_1based}`). The harness passes `-games 2` and does not pass `-repeat`; in fastchess 1.8.3 these are equivalent, because `-repeat` sets `games = 2` and the default is already 2 (fastchess `app/src/cli/cli.cpp` L654–660 `parseRepeat`, `man.md` L43–44 @ `v1.8.3-alpha`, commit `d7b47e8`; stats-provenance P-7, audit V33-12):

```text
-openings file={book} format={fmt} order={opening_order}
-srand {seed}
-rounds {rounds}
-games 2
-concurrency {concurrency}
-pgnout file={pgn_path} append=false nodes=true
-sprt elo0=… elo1=… alpha=… beta=… model={elo_model}
-log file={log_path} level=info compress=false realtime=false engine=true
```

The primary track is **nodes-only**: each Nabla engine receives `nodes=1000000000` and no `tc=`. At the pinned harness commit, `config.py` has `PRIMARY_TC = None`, `registration.py` has `H5_SPRT["tc"] = None`, and `match.py` refuses a `tc=` on a nodes-only run (repo `tools/benchmark/harness/config.py`, `registration.py` @ the pinned harness commit; A1-rev1 A1.5). `Threads=1` and `Hash=16` apply to opponents only, because Nabla has no such options (audit v3.3 §5–6; audit v2 changelog C16). Commands: `provision_linux.py`, then `run_harness.py` with sub-commands `shuffle-book` (`--book {8moves,noob,all}`), `check-book-disjoint`, `show-registration`, `validate-determinism`, `validate-ava-prime`, `measure-sigma-pg`, `run-h5`; `measure-sigma-pg` and `run-h5` require `--tuned PATH` (§10.3). An invalid run (any structural or post-run failure) writes only `<tag>.INVALID.json` (audit v3.3 changelog V33-9). At the pinned harness commit, the invalid cases also include any engine `info string error` and a run whose tuned and baseline `param_hash` are identical; the tuned file itself is validated against the engine's `Param_*` list using integer milli values (audit v3.3 changelog V33-10).

What the audit requires of this harness, and the state of the harness:

| Requirement | Source | Status |
| --- | --- | --- |
| All confirmatory and judging runs (H5, σ sample) are nodes-only, `nodes=1000000000`, no `tc=`. Any time forfeit or L2→L1 demotion invalidates the whole run, which is rerun with no clock ("from opening 1": audit v3.3 changelog V33-2); every forfeit and demotion is reported (count, opening index). The 0.5% void-pair rule is withdrawn | A1-rev1 A1.5 | Implemented: `PRIMARY_TC = None`; `match.py` refuses `tc=` on a nodes-only run and fails the run on any forfeit or demotion (`match.py` `post_run_validate`) |
| `-games 2 -repeat`, always with explicit `-rounds` | audit v3.3 §9.3, §9.5 | `match.py` passes `-games 2` without `-repeat`; equivalent in fastchess 1.8.3 (fastchess `app/src/cli/cli.cpp` L654–660 `parseRepeat`, `man.md` L43–44 @ `v1.8.3-alpha`, commit `d7b47e8`; stats-provenance P-7, audit V33-12) |
| Books shuffled once with a recorded seed; shuffled hashes committed; `order=sequential`; slices selected only with `start=` and `-rounds`; shuffled files never edited | audit v3.3 §9.3, §9.5, A1.7 | Seed 20261208 for both books. `8moves_v3.pgn.shuf` SHA256 `0a6876c64275bb3127ca5880e357c9cdaca32bfccb8b22ce2c688d0117ac2115`; `noob_3moves.epd.shuf` SHA256 `f3194cdd0521a900a7af68a83d82b6c14cd46ce603e1f202dfe038f6eea14ab8` (`tools/benchmark/harness/book_shuffle.lock.json` @ the pinned harness commit) |
| Assert `start + rounds − 1 ≤` the slice end so that no book wraps | audit v3.3 §9.3 harness requirements | The harness refuses to start when `start + rounds − 1` runs past the end of the slice (`book.py` `assert_no_wrap`; test `test_refuses_start_rounds_past_slice_end`). fastchess 1.8.3 indexes `start=` from 1 (`book.py` `assert_no_wrap` @ the pinned harness commit). |
| Every game tagged with `param_hash`, binary SHA256, fastchess version, book SHA256 | audit v2 changelog C10; audit v3.3 §5–6 | fastchess writes the games to the `-pgnout` PGN, with `nodes=true` and `append=false` (`match.py` `run_match`). Game results (W/L/D, pentanomial) are parsed from the fastchess summary (`parse_fastchess_summary`). Time forfeits are found by a regular expression over each game's text (`_TIME_FORFEIT_RE`). The opening index reported for a forfeit is inferred as `start + game_index//2` from the order of games in the PGN; whether fastchess writes games in pair order at `-concurrency 2` is not verified, so the reported forfeit opening indices are unverified (repo `tools/benchmark/harness/match.py` `post_run_validate`, `_TIME_FORFEIT_RE` @ the pinned harness commit). |
| Single H5 build named by commit and `param_hash` before any H5 game | audit v3.3 §9.2 "One-build rule", A1-rev1 A1.4 | `h5_build.json` still contains `"commit": "PLACEHOLDER"` and `"param_hash": "PLACEHOLDER"`; it also carries the A1-rev1 selection rule (repo `tools/benchmark/harness/h5_build.json` @ the pinned harness commit) |

## 3. Opponents

| Opponent | How it is run | Notes |
| --- | --- | --- |
| Nabla-L0 / L1 / L2 | `Level` option, `Temperature=0` | Self-play and ladder members |
| SF-1320 / 1500 / 1700 / 1900 | Stockfish 19, `UCI_LimitStrength=true`, `UCI_Elo` set to the number, `Threads=1`, `Move Overhead=100`; `Hash` not set | Anchors. The pool used 1320, 1500, 1700 and 1900 (repo `tools/benchmark/run_suite.py` @ dae48eb; audit v1 §2.1) |
| Maia-1100 / 1500 / 1900 | lc0 0.32.1, `WeightsFile=maia-*.pb.gz`, `Threads=1`, `nodes=1` | Net SHA256 values in §10.2 |
| AB-PeSTO-0 / 1 / 2 | `nabla-baselines --mode pesto --depth {0,1,2}` | See below |
| Material-1ply, Random | `nabla-baselines` | Floor references |

(audit v1 §2.1; brief §6 "Opponents / controls")

**AB-PeSTO definition.** Depth 0 is a 1-ply leaf evaluation (matched to Nabla Level 0); depth 1 is 1 ply plus capture quiescence (matched to Level 1); depth 2 is 2-ply alpha-beta plus capture quiescence (matched to Level 2). The baseline's quiescence cap `Q_MAX_PLY` is 12. It has no contempt option: draws and terminal positions return 0. It has no separate check extension: in check, its quiescence generates all legal evasions instead of captures only (repo `tools/baselines/src/main.rs` @ dae48eb). Nabla's draw contempt is `±0.15` and its Level 0 extends checks by one ply (§1.1), so the "depth-matched" labels are matched in nominal depth only.

**Compute is not matched.** Nabla's cost per node is 13.0 µs at L0, 8.23 µs at L1 and 8.31 µs at L2 (`exp8_perf.json`). PeSTO-2's 0.55 µs per node is derived from 0.44 ms and 798.3 nodes, using millisecond-quantised fastchess clocks (median 0 ms), so it is an order of magnitude only. Depth-matched is therefore not time-matched (brief §6 weakness 7).

### 3.1 Why the Stockfish `UCI_Elo` anchors are not calibrated at 10+0.1

- Stockfish documents `UCI_Elo` as calibrated at **120 s + 1 s**, anchored to CCRL 40/4 ratings. The v0.1 pool was played at **10+0.1** (audit v3.3 §3; audit v1 §3).
- Stockfish's own mapping between `UCI_Elo` and CCRL is described as good to roughly ±100 Elo (audit v2 "Precise answers (d)").
- Weak-move selection in `UCI_Elo` mode is randomised, so Stockfish games cannot be replayed bit for bit even with a fixed seed (audit v3.3 §3; audit v1 §6.2).
- Stockfish was searching a mean of roughly 9×10⁴ nodes per move (89,570 pooled; median about 51,980) while "playing 1500", so its limiter is move choice, not search budget (audit v1 §3).
- Therefore the label "SF-1500" in this document means "`UCI_Elo` set to 1500", not "a 1500-rated engine at 10+0.1". The Elo scale in §4 is internally consistent for this pool and time control; it is not a transferable CCRL Blitz rating (audit v1 §3 "Statistical consequence").
- **Extrapolation.** The lowest `UCI_Elo` is **1320**. Nabla-L0's Ordo rating, **963.9**, lies about 356 Elo below that floor. No anchor plays at that strength; the L0 rating is an extrapolation through weaker baselines (AB-PeSTO-0, Material-1ply, Random) and sparse connections. It must not be read as a CCRL rating (audit v3.3 §2.4 "Ordo ladder caveat"; audit v2 "Precise answers (d)").

Going forward, Stockfish, Maia and PeSTO ratings are **not** pinned in Ordo, and Stockfish controls are run at fixed nodes with `Threads=1`, `Hash=16` and a hash clear per game. Results are reported relative to the Nabla baseline or left floating (audit v3.3 §2.4 "Going forward (S6)", §3, §9.4). The judging harness lists Stockfish ladders at depth 1–3 and at 64, 256, 1024 and 4096 nodes (repo `harness/config.py` @ the pinned harness commit).

## 4. Ordo ratings and their 95% CIs

### 4.1 How the ratings were computed

The suite ran Ordo on the combined pool PGN with the four Stockfish anchors fixed at their nominal values:

```text
ordo -q -W -M -p {combined_pgn} -m {anchors.csv} -s 1000 -c {ordo_csv} -o {ordo_txt}
```

(repo `run_suite.py` @ dae48eb; audit v1 §2.4 gives the same flags)

| Flag | Meaning | Used |
| --- | --- | --- |
| `-m anchors.csv` | Pin SF-1320/1500/1700/1900 at 1320/1500/1700/1900 | yes |
| `-W` | Fit the White advantage | yes |
| `-M` | Force maximum-likelihood fit | yes |
| `-s 1000` | 1000 simulations for the error margins | yes |
| `-F` | Confidence level for the margins; default 95.0 | omitted, so 95% |
| `-D`, `-d`, `-k` | Draw-rate fitting, draw rate, its uncertainty (defaults 50.0 and 0.0) | not used |

(audit v2 "Precise answers (b)"; repo `docs/research/harness-investigations.md` @ the pinned harness commit; Ordo version "1.0" in `hashes.lock.json` @ the pinned harness commit)

What the published `±` means:

- The `±` after an Ordo rating (for example `1607.0 ± 24.2`) is Ordo's **95% confidence half-width** from 1000 simulations. It is not a one-sigma error (audit v2 (b)). For the eight mid-ladder players (Nabla-L2, AB-PeSTO-2, Maia-1900, Maia-1500, Nabla-L1, AB-PeSTO-1, Maia-1100, Nabla-L0) it is an **"Ordo ± likely understated 1.21–1.39× (pair-level, 1 virtual draw)"**. For the same eight players, the game-level ratio at 1 virtual draw is 1.22–1.43×, and at 0.2 virtual draws the pair-level ratio reaches 1.41 (audit v3.3 changelog V33-30). The range is not applied as a correction to any individual Ordo ±. The three bottom-ladder players (AB-PeSTO-0, Material-1ply, Random) are labelled **"poorly determined; Ordo and refit disagree by ~100 Elo"**, with no understated label: there Ordo's ± is not consistently wider than the bootstrap's; the ratio is indeterminate; over the three players, pair and game bootstrap, it is 0.80–0.82 at 1 virtual draw, 0.96–1.01 at 0.5 and 1.16–1.23 at 0.2, and their refit ratings differ from Ordo by 97–113 Elo (stats-provenance P-3, P-3 (D); `bench/provenance/out_p3c.txt`; audit v3.3 changelog V33-23). From phase 3 on, pair-clustered bootstrap CIs are primary and Ordo is secondary (audit v3.3 changelog V33-30).
- The simulations redraw **every game** from three-way win/draw/loss probabilities implied by the current ratings. This is **game-level** resampling, not resampling of colour-reversed pairs. With positive correlation inside pairs it would understate the uncertainty of a paired experiment; the observed pair correlation on Nabla-involving matches ranges from about −0.16 to +0.11 (recomputed −0.156 to +0.111). Each correlation estimate has a standard error of about 0.1–0.19 (SE ≈ 1/√(n−1): about 0.19 at 30 pairs and about 0.10 at 100 pairs), so all are consistent with 0. The bias is expected to be modest, but the Ordo error is not a pentanomial CI (audit v2 (b); audit v3.3 §2.4).
- The Ordo claims in the last two points come from the audit author's reading of the Ordo source. They have not been independently verified against the Ordo source.
- The line `Draw rate (equal opponents) = 50.00 % +/- 0.00` in the Ordo report is the **frozen default** (the suite did not pass `-D`), not an estimate from the data. The White advantage was fitted: `10.11 +/- 4.53` (audit v2 (c); repo `harness-investigations.md` @ the pinned harness commit).

### 4.2 The v0.1 ladder

Anchors pinned (audit v3.3 §2.4 "Ordo ladder caveat"). "Implied CI" is the rating ± the Ordo error (audit v1 §2.4).

| Engine | Ordo | 95% error | Pair-clustered refit bootstrap ± (B = 2,000) | Implied 95% CI | Games |
| --- | ---: | ---: | ---: | --- | ---: |
| SF-1900 (anchor) | 1900.0 | pinned | pinned | — | 60 |
| SF-1700 (anchor) | 1700.0 | pinned | pinned | — | 160 |
| **Nabla-L2** | **1607.0** | 24.2 | 33.7 | [1582.8, 1631.2] | 1700 |
| AB-PeSTO-2 | 1547.6 | 34.0 | 46.5 | [1513.6, 1581.6] | 400 |
| SF-1500 (anchor) | 1500.0 | pinned | pinned | — | 200 |
| Maia-1900 | 1450.7 | 31.0 | 41.2 | [1419.7, 1481.7] | 520 |
| Maia-1500 | 1356.0 | 26.7 | 36.2 | [1329.3, 1382.7] | 1100 |
| **Nabla-L1** | **1336.7** | 29.4 | 38.1 | [1307.3, 1366.1] | 1260 |
| AB-PeSTO-1 | 1334.2 | 34.2 | 43.0 | [1300.0, 1368.4] | 600 |
| SF-1320 (anchor) | 1320.0 | pinned | pinned | — | 160 |
| Maia-1100 | 1235.6 | 31.7 | 40.1 | [1203.9, 1267.3] | 1000 |
| **Nabla-L0** | **963.9** | 43.4 | 52.7 | [920.5, 1007.3] | 1100 |
| AB-PeSTO-0 | 119.7 | 155.7 | 126.7 | [−36.0, 275.4] | 400 |
| Material-1ply | 116.6 | 155.6 | 123.9 | [−39.0, 272.2] | 700 |
| Random | −211.0 | 169.9 | 135.6 | [−380.9, −41.1] | 200 |

(audit v1 §2.4 ladder table; values equal `benchmarks/results/ordo_ratings.csv` and `ordo_report.txt` per the audit; brief §6 "Reported results" gives the same three Nabla rows)

The column "Pair-clustered refit bootstrap ± (B = 2,000)" gives the pair-clustered refit bootstrap 95% half-width (B = 2,000, seed 20261208). The Stockfish anchors are pinned and carry no ±.

- **Mid-ladder (Nabla-L2, AB-PeSTO-2, Maia-1900, Maia-1500, Nabla-L1, AB-PeSTO-1, Maia-1100, Nabla-L0):** "Ordo ± likely understated 1.21–1.39× (pair-level, 1 virtual draw)", the bootstrap/Ordo ratio for these eight players. For the same eight players, the game-level ratio at 1 virtual draw is 1.22–1.43×, and at 0.2 virtual draws the pair-level ratio reaches 1.41 (audit v3.3 changelog V33-30).
- **Bottom of the ladder (AB-PeSTO-0, Material-1ply, Random):** "poorly determined; Ordo and refit disagree by ~100 Elo". For these three, Ordo's ± is not consistently wider than the bootstrap's; the ratio is indeterminate; over the three players, pair and game bootstrap, it is 0.80–0.82 at 1 virtual draw, 0.96–1.01 at 0.5 and 1.16–1.23 at 0.2, and their refit ratings differ from Ordo by 97–113 Elo (AB-PeSTO-0 216.8 vs 119.7, Material-1ply 215.1 vs 116.6, Random −98.1 vs −211.0), so the two ± values are not measuring the same thing there.

(stats-provenance P-3, P-3 (D); `bench/provenance/out_p3c.txt`; audit v3.3 changelog V33-23)

Nabla-L0 (963.9) is below the Stockfish floor and is an extrapolation (§3.1). The three Nabla ratings are "OK as 95% game-level Ordo; not pentanomial; L0 extrapolated" (audit v3.3 §7 rows 1–3).

## 5. Head-to-head results

### 5.1 Method

Head-to-head Elo differences use the suite's **pentanomial** normal approximation over colour-reversed game pairs (audit v1 §2.1, §4). Each pair has a score in {0, 0.25, 0.5, 0.75, 1}; the approximation uses the variance of the pair score, so it accounts for correlation between the two games of a pair. The Elo value is the logistic Elo of the mean score, `−400·log10(1/p − 1)` (audit v2 (a)). The 95% CI bounds are in Elo space and are **not symmetric** about the point estimate. The suite's printed `±` is half of the CI width; writing `point ± err` as if it were a symmetric interval is misleading (for L2 vs SF-1500, point minus err is below zero, yet the CI lower bound is above zero) (audit v1 §2.1 "Notation", §2.4 "Misleading `±` presentation").

The suite's code clamps the inputs of the Elo transform (repo `tools/benchmark/run_suite.py` @ dae48eb):

- `score_to_elo` clamps the score to [1e-4, 1 − 1e-4], which gives ±1599.98 Elo at the limit.
- For the CI bounds, scores are clamped to [0.5/(g+1), 1 − 0.5/(g+1)], where g is the number of games. At 200 games the upper clamp is 1041.26 Elo; at 100 games it is 921.28 Elo.

A CI bound that equals a clamp value is a **code clamp, not the end of a measured interval**: it means the bound lies at or beyond the clamp. The suite `±` for such a row inherits the clamp. This applies to the L0 vs AB-PeSTO-0 row in §5.2 and to the L2 vs L0 and L0 vs Material-1ply rows, which are not in that table. The L0 No Exchange ablation (−919.5) has the same clamp on its lower bound (−1041.26) (repo `benchmarks/results/exp3_ablations.json` @ dae48eb).

Rates (tactics, endgames, blunders) use Wilson 95% intervals (audit v1 §0, §2.7). A CI is called significant when it excludes 0. The table in §5.2 shows 11 of the 29 pool pairings (plus 2 book checks). None of these comparisons has a family-wise correction; only the ablations use Holm–Bonferroni, within a family (audit v1 §4, §5 item 1). Some pairings not listed: L1 vs Maia-1500 +8.69 [−35.14, 52.79], p = 0.70; AB-PeSTO-0 vs Material-1ply +1.74 [−33.25, 36.76]; L2 vs L0 +726.94 [593.88, 1041.26, the upper bound being the code clamp] (repo `benchmarks/results/exp2_elo_pool.json` @ dae48eb).

### 5.2 Results (Exp 2, `8moves_v3.pgn`, 10+0.1)

CI bounds are exactly `ci95_low`/`ci95_high` from `exp2_elo_pool.json` (audit v3.3 §2.4).

| Pairing | Games | W–L–D | Draw % | Elo | 95% CI | Suite `±` | p | CI excludes 0? |
| --- | ---: | --- | ---: | ---: | --- | ---: | ---: | --- |
| L2 vs L1 | 200 | 174–16–10 | 5.0 | +372.25 | [307.52, 464.63] | 78.56 | < 10⁻⁶ (normal approx.) | yes |
| L1 vs L0 | 200 | 184–13–3 | 1.5 | +442.79 | [370.51, 556.41] | 92.95 | < 10⁻⁶ (normal approx.) | yes |
| L2 vs SF-1320 | 100 | 74–18–8 | 8.0 | +219.87 | [149.92, 310.66] | 80.37 | 8.4×10⁻¹³ | yes |
| L2 vs SF-1500 | 100 | 58–40–2 | 2.0 | +63.23 | [0.30, 130.59] | 65.14 | 0.0489 | barely |
| L2 vs SF-1700 | 100 | 32–68–0 | 0.0 | −130.94 | [−214.90, −59.60] | 77.65 | 2.1×10⁻⁴ | yes (negative) |
| L1 vs SF-1320 | 60 | 36–24–0 | 0.0 | +70.44 | [−17.85, 168.99] | 93.42 | 0.119 | **no** |
| L2 vs Maia-1500 | 200 | 137–36–27 | 13.5 | +193.17 | [149.49, 243.25] | 46.88 | 2.5×10⁻²³ | yes |
| L2 vs Maia-1900 | 200 | 116–34–50 | 25.0 | +151.35 | [111.62, 195.20] | 41.79 | 6.0×10⁻¹⁶ | yes |
| L2 vs AB-PeSTO-2 | 200 | 105–73–22 | 11.0 | +56.07 | [12.29, 101.70] | 44.71 | 0.0119 | yes |
| L1 vs AB-PeSTO-1 | 200 | 77–102–21 | 10.5 | −43.66 | [−89.31, 0.54] | 44.93 | 0.053 | **no** |
| L0 vs AB-PeSTO-0 | 200 | 198–2–0 | 0.0 | +798.25 | [645.78, ≥1041 (clamped)] | 197.74 (clamp) | ~0 | yes |

(audit v3.3 §2.4 "corrected H2H table (S3)"). The Games column is the `games` field of `exp2_elo_pool.json`; the same file's CI, Elo, `±` and p fields were checked against this table. The two p values below 10⁻⁶ are normal-approximation tails at z = 19–25 and are not meaningful as written; they are shown as `< 10⁻⁶`. The L0 vs AB-PeSTO-0 upper CI bound 1041.26 and its `±` 197.74 are set by the CI score clamp (§5.1), so the bound is written `≥1041 (clamped)`.

How to read specific rows:

- **L2 vs SF-1500.** The pentanomial interval is [0.30, 130.59], whose lower bound is barely above 0 (p = 0.0489). An independent-game (win/loss/draw, non-paired) interval for the same result is approximately [−3.75, +135.3] and includes 0. The result is therefore model-dependent and borderline; the audit rates the wording "beats SF-1500" as overstated (audit v3.3 §2.4 "Independent WLD CI", §7 row 5).
- **L1 vs SF-1320** (+70.44, [−17.85, 168.99]) and **L1 vs AB-PeSTO-1** (−43.66, [−89.31, 0.54]) have intervals that include 0. These results do not distinguish the engines.
- **L2 vs SF-1700** has a negative interval: L2 scored below the SF-1700 setting.
- **L2 vs AB-PeSTO-2** (p = 0.0119) is borderline and has no multiplicity correction (audit v1 §7 row 12).
- Level scaling: the L2-vs-L1 and L1-vs-L0 rows are 200 games each on `8moves_v3` (brief §6 "Reported results").

### 5.3 Draw rates and pair correlation

| Aggregate | Draws / games | Draw % |
| --- | --- | ---: |
| Full Ordo pool | 648 / 4780 | 13.56% |
| Nabla vs Nabla | 13 / 600 | 2.17% |
| Matches involving SF | 31 / 580 | 5.34% |
| Matches involving Maia | 445 / 2220 | 20.05% |
| Matches involving PeSTO | 230 / 1400 | 16.43% |
| Exp 0 L0 / L1 / L2 self-play (`Temperature=30`) | 7.5% / 5.0% / 12.0% | — |

(audit v3.3 §2.4 "Per-pairing draw rates")

The four sub-aggregates (Nabla vs Nabla, SF, Maia, PeSTO) overlap; for example SF and Maia share 220 games. They must not be summed.

### 5.4 Other published numbers

Methods for these are in §1.2 and §2.1. Intervals are the audit's recomputations, which matched the committed JSON.

**Tactics** (Wilson 95%; `go movetime 5000` for Nabla and PeSTO, `go nodes 1` for Maia; at 5 s Nabla-L2 and PeSTO-2 stop at their own depth cap, so this is not a fixed-node comparison) (audit v1 §2.7):

| Engine | WAC-300 | Wilson 95% | BK-24 | Wilson 95% |
| --- | --- | --- | --- | --- |
| Nabla-L0 | 43/300 = 14.33% | [10.82%, 18.75%] | 1/24 = 4.17% | [0.74%, 20.24%] |
| Nabla-L1 | 62/300 = 20.67% | [16.47%, 25.61%] | 2/24 = 8.33% | [2.32%, 25.85%] |
| Nabla-L2 | 85/300 = 28.33% | [23.53%, 33.68%] | 5/24 = 20.83% | [9.24%, 40.47%] |
| AB-PeSTO-2 | 92/300 = 30.67% | [25.72%, 36.10%] | 3/24 = 12.50% | [4.34%, 31.00%] |
| Maia-1500 | 39/300 = 13.00% | [9.66%, 17.28%] | 4/24 = 16.67% | [6.68%, 35.85%] |

PeSTO-2 has the higher point estimate on WAC (two-proportion z = −0.63, not significant). On BK, L2 vs PeSTO-2 gives z = +0.77 and L2 vs Maia gives z = +0.37, both not significant; the intervals overlap heavily (audit v1 §2.7).

**Endgame conversion** against Stockfish depth 8 (`Threads=1`, `Hash=16`), 200 Stockfish-verified won positions per ending, Nabla at `go movetime 2000`, 50-move cap, Wilson 95% (audit v1 §2.8; brief §6):

| Config | KQK | KRK | KPK |
| --- | --- | --- | --- |
| L0 | 103/200 = 51.5% [44.6, 58.3] | 12/200 = 6.0% [3.5, 10.2] | 56/200 = 28.0% [22.2, 34.6] |
| L1 | identical to L0 | identical | identical |
| L2 | 190/200 = 95.0% [91.0, 97.3] | 97/200 = 48.5% [41.7, 55.4] | 149/200 = 74.5% [68.0, 80.0] |
| L2, confinement ablated | 119/200 = 59.5% [52.6, 66.1] | 15/200 = 7.5% [4.6, 12.0] | 77/200 = 38.5% [32.0, 45.4] |

Endgames are not scored against tablebases; 50-move and repetition failures dominate KRK (audit v1 §2.8). L1 is identical to L0 in every counter, including mean plies and termination reasons; this is plausible because there are no captures to resolve in KQK, KRK and KPK, but it is not otherwise explained.

**Ablations** (n = 200 games per variant, Holm–Bonferroni within level; the `±` is the suite half-width): L0 No Exchange −919.5 ± 155.7; L0 No Pawns −90.6 ± 43.2; L0 `λ=0` −43.7 ± 34.8 (Holm p = 0.051); `χ=0` within noise (−3.5 to −15.7); L1 No Pawns and No King significant after Holm (brief §6 "Reported results"; audit v1 §2.5). There is no Level 2 per-term ablation matrix (audit v1 §5 item 7).

**Static evaluation versus Stockfish depth 10** (2,000 quiet positions, Nabla Level 1 `eval`): Spearman ρ = 0.8645, Pearson r = 0.9072, MAE = 1.785 pawns, sign agreement 87.5%. The Pearson value is the field `pearson_r_cap15`, with deltas capped at ±15 pawns. The sign agreement is 0.8747, that is 87.47% (87.5% rounds up); it is computed over the 1,485 positions with |Stockfish eval| ≥ 0.5 pawns. No uncertainty is published for these (audit v1 §2.9; brief §6).

Approximate 95% intervals: Spearman [0.845, 0.882], Pearson [0.898, 0.916], sign agreement [85.7%, 89.2%]. Method: Fisher z with SE = 1/√(n−3) for Pearson (n = 2,000) and the Bonett–Wright form (1.06/√(n−3)) for Spearman; Wilson score interval for sign agreement, which is computed over the n = 1,485 positions with |Stockfish eval| ≥ 0.5 pawns, not all 2,000; the intervals are the outward-rounded union of these analytic intervals and a bootstrap over positions. The positions are not independent (up to 6 come from one game), so these intervals are optimistic (stats-provenance P-2, audit V33-12).

**Temperature.** At `τ=2.0` the JSON Elo is −1599.98 (a score clamp); the report softens it to `<-921` (audit v1 §2.6).

**Performance** (Exp 8, i7-7700HQ, 5-run median, committed): L0 0.36 ms and 13.0 µs per node; L1 12.54 ms and 8.23 µs; L2 21.02 ms and 8.31 µs; WASM output bit-identical on 48/48 checks; WASM slowdown 1.42× at L2 (brief §6). The committed Exp 8 results also give the WASM slowdowns at L0 (4.89×) and L1 (1.24×) (repo `benchmarks/results/exp8_perf.json` `wasm_slowdown_x` @ dae48eb). A live re-run on a Linux host (rustc 1.100.1) matched nodes, evaluations, checksums and the parameter hash bit for bit; only latency differs, as it is hardware-specific. The nodes and evaluations columns are totals over the 16 bench FENs, while the median time is per decision (audit v3.3 §2 "Exp 8 live re-run"):

| Level | Nodes (16-FEN total) | Evals (16-FEN total) | Median ms per decision (live) | Median nps (live) | Checksum |
| --- | ---: | ---: | ---: | ---: | --- |
| L0 | 446 | 427 | 0.14 | 193,913 | `6a47b1a12c5224eb` |
| L1 | 24,372 | 21,117 | 4.92 | 309,316 | `df8495f55e672e45` |
| L2 | 40,477 | 36,164 | 7.94 | 318,721 | `8bd5497f52f9efa6` |

## 6. What the site's deltas are

The site shows ladder captions such as "+107 Elo above SF-1500", "+59.4 above PeSTO-2" and "+844 above AB-PeSTO-0" (audit v1 §5 item 4, citing `web/src/components/charts/EloLadderChart.tsx` L267–L270). These are **differences between two Ordo ladder ratings**. They are not match results, and no interval is published for them. The match results for the same pairs are in §5.2.

| Site caption | Ordo ladder values (§4.2) | Actual head-to-head match (§5.2) |
| --- | --- | --- |
| "+107 above SF-1500" (± 34 from the refit bootstrap, see below) | Nabla-L2 1607.0; SF-1500 1500.0, a pinned nominal anchor | L2 vs SF-1500: +63.23, 95% CI [0.30, 130.59], 100 games (58–40–2) |
| "+59.4 above PeSTO-2" | Nabla-L2 1607.0; AB-PeSTO-2 1547.6 (error 34.0) | L2 vs AB-PeSTO-2: +56.07, 95% CI [12.29, 101.70], 200 games (105–73–22) |
| "+844 above PeSTO-0" | Nabla-L0 963.9; AB-PeSTO-0 119.7 (error 155.7) | L0 vs AB-PeSTO-0: +798.25, 95% CI [645.78, ≥1041 (clamped)], 200 games (198–2–0) |

(site captions and the Ordo subtractions: audit v1 §5 item 4, §7 rows 7, 13, 14; Ordo values: audit v1 §2.4 ladder; match results: audit v3.3 §2.4)

Why the ladder difference differs from the match result:

- The SF-1500 end of "+107" is a pinned nominal anchor, played at a time control far from its calibration (§3.1). The ladder difference inherits that scale.
- The AB-PeSTO-0 rating, 119.7, carries an Ordo error of 155.7 and sits far below the Stockfish floor, so the "+844" rests on an extrapolated part of the scale (§3.1, §4.2).
- Ordo errors are game-level 95% half-widths and cover each rating separately (§4.1).
- The audit rates "+107" as "no CI / overstated" and "+59.4" and "+844" as "no CI" (audit v1 §7).

No interval is published for the ladder differences. Rough 95% bounds are available; they assume independence and ignore covariances, so they are indicative only and are not a substitute for match CIs: +59.4 ± 41.7; +844.2 ± 161.6. The bounds are ± √(e₁² + e₂²), where e₁ and e₂ are the two engines' Ordo 95% half-widths in the §4.2 table, and those Ordo errors are likely understated (§4.1). For "+107" (conditional on the pin only), the half-width quoted is **± 34**, from a covariance-aware refit bootstrap; the quadrature of the Ordo errors gives ± 24.2, which is Nabla-L2's own Ordo error, since SF-1500 is pinned (stats-provenance P-3, audit V33-12). This ± 34 applies to "+107" only and is not carried over to other players; the refit bootstrap gives ±33.7 pair-clustered and ±34.3 game-level. Per-player bootstrap ± values are in the §4.2 table (stats-provenance P-3 (D)).

**Node and time ratios against SF-1500.** The site's "53× fewer nodes" and "20× less time" than SF-1500 are not computed from the L2 vs SF-1500 games. Their inputs (89569.5/1701.5 for nodes; 325/16.07 for time) are unweighted means of per-match means over all of each engine's matches. In the L2 vs SF-1500 games themselves, SF-1500 used 90,887.7 nodes per move against L2's 1,973.4, a ratio of 46.1×; the times were 317.24 ms against 20.24 ms, a ratio of 15.7×. These are ratios of means. The medians in the same record are 50,727.5 nodes for SF-1500 against 1,528.5 for L2, a median ratio of 33.2×, and 134 ms against 14 ms, a median ratio of 9.6× (the millisecond values are quantised): mean ratio 46.1×, median ratio 33.2× for nodes; mean ratio 15.7×, median ratio 9.6× for time. The site's ratios are larger, in the project's favour, than both. These ratios are also not a compute-matched comparison, because Stockfish's limiter in `UCI_Elo` mode is move choice (§3.1) (`exp2` match 23 and `compute_agg` L551–L556; audit v1 §7 row 6).

## 7. Sequential testing (SPRT/GSPRT) and the H5 pre-registration

The v0.1 suite contains no SPRT, although the protocol calls for one (audit v1 §4). Judging a tuned build uses the protocol below.

### 7.1 Test model

- Pentanomial GSPRT over colour-reversed game pairs, via fastchess `-sprt` (repo `harness/match.py`, `harness/gsprt.py` @ the pinned harness commit; protocol text in repo `docs/research/hypotheses-and-protocol.md` @ dae48eb). A pair counts as two games.
- Two Elo scales are used and must not be mixed: **logistic Elo** `−400·log10(1/p − 1)` on the mean game score, and **normalised Elo (nElo)** `NE·(μ − 0.5)/σ_pg` with `NE = 800/ln(10) ≈ 347.4356`, where `σ_pg = √(2·Var(pair score))` (audit v2 (a)).
- Wald bounds on the log-likelihood ratio, `a = ln(β/(1−α))` and `b = ln((1−β)/α)`:

| α | β | Lower bound | Upper bound |
| ---: | ---: | ---: | ---: |
| 0.05 | 0.05 | −2.9444 | +2.9444 |
| 0.00625 | 0.05 | −2.9895 | +5.0239 |

(audit v2 (a))

- Self-play variance from the Exp 0 gate (`Temperature=30`, 4+0.04): `σ_pg` = 0.419 / 0.501 / 0.455 for L0 / L1 / L2 (audit v3.3 §9.6). At those values nElo 5 equals about 4.19 / 5.01 / 4.55 logistic Elo (audit v2 (a)). These `σ_pg` values are **provisional**: they come from a different regime (`T=30`, 100 pairs per level, 4+0.04) from judging (`T=0`) (audit v3.3 "Addendum (N-E)", §9.6). Each is estimated from n = 100 pairs, so its relative standard error is about 7% (0.419 ± 0.030, 0.501 ± 0.036, 0.455 ± 0.032 at 1σ; about ±14% at 95%). The relative standard error of a sample standard deviation is approximately 1/√(2(n−1)) = 1/√198 ≈ 7% at n = 100 pairs; this is the conservative normal-theory value, and a bootstrap of the pairs gives 4.9–6.4% (stats-provenance P-1, audit V33-12).

### 7.2 Confirmatory family

| ID | Design | Level(s) | How counted |
| --- | --- | --- | --- |
| H5 | SPRT, logistic [0, 10] | 1 | 1 sequential test |
| H2 | SPRT, logistic [0, 10] | 0 and 1 | 1 intersection test: accepted only if both levels accept H₁ |
| H3 | SPRT, logistic [0, 10] | 0 | 1 sequential test |
| H7 | TOST, ±15 Elo | per protocol | 1 TOST |
| H1, H4, H6, H9 | Fixed-n 95% CI | — | Outside the 0.00625 family; reported with their registered 95% CIs |

(audit v3.3 §9.2 "Bonferroni family")

Each sequential or TOST test uses α_i = 0.05/8 = **0.00625** (Bonferroni, not Holm). A-vs-A′ is an active-perturbation check outside the family (audit v3.3 §9.2, A1.6; amendment A2 erratum 1). The registered protocol text describes this as "Holm–Bonferroni … worst-case 0.05/8 fixed upfront for sequential/TOST", and the amendment calls the same α "Bonferroni"; α is unchanged at 0.00625, only the label differs (repo `docs/research/hypotheses-and-protocol.md` @ dae48eb; audit v3.3 §9.2, A1.6). The family has 8 members (H1–H7, H9), but only 4 of them (H2, H3, H5, H7) are tested at 0.00625. H1, H4, H6 and H9 keep uncorrected 95% CIs. So this is not a family-wise 5% control over all eight; what is controlled is the error rate over the four sequential/TOST tests, which is at most 4 × 0.00625 = 2.5%. H5 is the confirmatory test for tuning: logistic `[0, 10]`, α = 0.00625, β = 0.05, Level 1; the success criterion is that the SPRT accepts H₁ (audit v3.3 A1.1; repo `docs/research/hypotheses-and-protocol.md` §2.1 @ dae48eb).

### 7.3 Canonical H5 command

```text
fastchess \
  -engine cmd=./nabla name=Nabla-L1-tuned \
      nodes=1000000000 \
      option.Level=1 option.Temperature=0 \
      option.Param_...=... \
  -engine cmd=./nabla name=Nabla-L1-base \
      nodes=1000000000 \
      option.Level=1 option.Temperature=0 \
  -openings file=books/8moves_v3.shuffled_SEED.pgn format=pgn \
      order=sequential start=1 \
  -rounds 20000 -games 2 -repeat \
  -sprt elo0=0 elo1=10 alpha=0.00625 beta=0.05 model=logistic \
  -concurrency N \
  -pgnout file=h5.pgn
```

(audit v3.3 §9.3, which includes `start=1`). The command is nodes-only: there is no `tc=`, per A1-rev1 A1.5 (audit v3.3 §9.3). The shuffled file is `books/8moves_v3.shuffled_SEED.pgn` in the audit; the harness names its shuffled file `8moves_v3.pgn.shuf` (§2.2). `-games 2 -repeat` is equivalent to `-games 2` alone in fastchess 1.8.3 (§2.2). The harness implementation is in §2.2.

### 7.4 Pre-registration Amendment A1-rev1

Dated **2026-12-08 08:52 IST**, before any confirmatory game, binding for all confirmatory runs. It supersedes Amendment A1 of 08:45 IST and any conflicting text above it in the audit; it records Project Lead rulings of 08:47–08:50 IST (audit v3.3, heading of the Amendment A1-rev1 section). The rules below are paraphrased from audit v3.3.

| # | Rule |
| --- | --- |
| A1.1 | **H5 unchanged as registered:** logistic [0, 10], α = 0.00625, β = 0.05, Level 1. The target is not changed to +5. Effects smaller than the H5 design are reported only from the exploratory track (nElo [0, 5], α = β = 0.05, 28,000-round cap), with CIs, and are never called a confirmed gain. (A1-rev1 A1.1, audit v3.3.) **[Post-registration figures: stats-provenance P-4, P-14; A3.1]** Power of the registered H5 test (logistic Elo [0, 10], α = 0.00625, β = 0.05, 20,000-round cap) at true +5 logistic Elo: P(H1) 0.3243 ± 0.0015 (P-4; shape L1, σ_pg 0.5025, Level 1, provisional T = 30); direct Monte Carlo cross-check, across gate shapes: 0.3266 ± 0.0015 (shape L1, σ_pg 0.5025), 0.3499 ± 0.0015 (shape L2, σ_pg 0.4555), 0.3550 ± 0.0015 (shape L0, σ_pg 0.4198). The 0.3243 (P-4) and 0.3266 (P-14 cross-check) are two separately seeded runs of the same quantity and agree within 1.1 SE. The σ_pg values for the gate shapes are provisional T = 30 measurements, one per level, and shape L1's 0.5025 was measured at Level 1; the cross-check values by shape use each shape's pentanomial as the input distribution and are not results at Levels 0 and 2. |
| A1.2 | **Truncation:** H5 caps at 20,000 rounds (40,000 games). Undecided at the cap is **inconclusive**, reported with the 98.75% pentanomial CI. The CI is a reporting rule only, never a pass. (A1-rev1 A1.2, audit v3.3) |
| A1.3 | **σ_pg at T = 0:** measured from ≥ 500 reverse pairs, tuned vs baseline, Level 1, on openings 34,201–34,700 of the once-shuffled book. That slice is **excluded from H5 by index**: H5 uses at most openings 1–34,200 from `start=1`. The book file is never edited. Amendment A3.2 replaces the earlier rule (raise `-rounds` to ⌈p90/2⌉ if the H5 p90 at the measured σ exceeds 40,000 games) with: **rounds = min(34,200, max(20,000, ⌈1.10 × corrected p90⌉)), where corrected p90 = 19,826 × (σ_pg/0.5025)² rounds, the P-10 L1 anchor scaled to the measured σ_pg (anchor 39,652 ± 149 games = 19,826 ± 75 rounds at σ_pg 0.5025)**. The 1.10 margin covers noise in the σ_pg estimate (about 1.6σ one-sided at 500 pairs), not model bias (amendment A3.2, heading "recompute_h5_p90 anchor and margin", "Rule" line; stats-provenance P-15). The 34,200-round cap binds at σ_pg ≥ 0.6293; for 0.6293 ≤ σ_pg < 0.65 the effective margin is below 1.10, falling toward 1.031 as σ_pg approaches 0.65 from below; at σ_pg ≥ 0.65 the stop rule applies and H5 does not run (amendment A3 erratum 2, item 2 "Cap truncation of the margin (A3.2)"). Stop rule of A3.2 (heading "recompute_h5_p90 anchor and margin", "Unchanged: σ stop rule" line): stop and report if σ_pg ≥ 0.65 or p90 > 34,200 rounds. At σ_pg 0.5025 the rule gives 21,809 rounds (amendment A3.2, heading "recompute_h5_p90 anchor and margin", "Reference point at σ_pg = 0.5025" line). Any σ_pg output produced before amendment A3, or before the X1 and G-B harness fixes are cleared, is void and is never used to set N (amendment A3.3). (A1-rev1 A1.3; audit v3.3 §9.6 item 1; amendment A3.2, heading "recompute_h5_p90 anchor and margin", "Rule" line) |
| A1.4 | **H5 build selection** (tuning plan v2.1 as written). **Candidates: exactly two**, fit 1 at **ρ = 1e-4** and **ρ = 1e-3**, with one fixed seed; there is no seed sweep, because the fit is deterministic. Fit 2 (ρ = 0, diagnostic) is never a candidate. Compare validation loss on the **full validation split in f64**, not the 200k training subsample. **Tie** if the relative difference, abs(loss(1e-4) − loss(1e-3)) / loss(1e-3), is below 1e-3; a tie goes to **ρ = 1e-3** (stronger prior); otherwise the lower loss wins. **Stop rule:** any T-a, T-b, T-c or T-sat trip in fit 1 (either ρ candidate) or in fit 2 **stops H5** until Project Lead rules; T-edge alone does not stop it. If Project Lead clears a trip, it names the build by dated amendment. No candidate is dropped automatically: a trip in either ρ candidate stops H5 even if the other is clean. If every candidate trips, there is no H5 run, only a report to Project Lead. **Reported with the H5 result:** T-edge and soft-flag status of the chosen build (for example x_0 or ξ at a range edge); and, whenever the tie rule picks ρ = 1e-3, the Φ readouts (T-a, T-b, T-c) for both ρ candidates. Commit and `param_hash` recorded before the first game. If k > 1 builds are ever screened by games before H5, every confirmatory α_i becomes α_i/k. Declared before the first fit. (A1-rev1 A1.4, audit v3.3) |
| A1.5 | **Clock:** all confirmatory and judging runs (H5, σ sample) are **nodes-only** (`nodes=1000000000`), **no `tc=`**. If any run shows a time forfeit or an L2→L1 demotion, the **whole run is invalid** and is rerun with no clock ("from opening 1": audit v3.3 changelog V33-2); every forfeit and demotion is reported (count, opening index). The 0.5% void-pair rule is withdrawn. (A1-rev1 A1.5, audit v3.3) |
| A1.6 | **Multiplicity:** α_i = 0.05/8 for each sequential/TOST test (Bonferroni); H2 is one intersection test across L0 and L1. Fixed-n hypotheses keep registered 95% CIs. A-vs-A′ is an active-perturbation check outside the family. (A1-rev1 A1.6, audit v3.3; amendment A2 erratum 1) |
| A1.7 | **Opening partition** (commands in audit v3.3 §9.5). Shuffled `8moves_v3`: H5 `start=1`, rounds ≤ 34,200; σ sample `start=34201 -rounds 500`. Shuffled `noob_3moves.epd` (official-stockfish/books; SHA256 `2011193b4854e9a8cfdc05312ca2dbaffa6ceae3abbdee20e2ead2a18a603347`; 150,932 positions; FEN overlap with the 34,700 `8moves_v3` positions = **0**): A-vs-A′ `start=1`, ≤ 20,000 rounds; exploratory `start=20001 -rounds 28000`. Shuffled files are never edited; no run wraps a book. If H5 needs more than 34,200 rounds: stop and report to Project Lead. (A1-rev1 A1.7; audit v3.3 §9.5) |

The book partition, as commands (audit v3.3 §9.5):

| Run | Book | Openings (1-based, `order=sequential`) |
| --- | --- | --- |
| H5 confirmatory | shuffled `8moves_v3` | `start=1`, rounds ≤ 34,200 |
| σ_pg sample (T = 0) | shuffled `8moves_v3` | `start=34201 -rounds 500` |
| A-vs-A′ (active-perturbation check) | shuffled `noob_3moves` | `start=1`, rounds ≤ 20,000 |
| Exploratory nElo (α = 0.05) | shuffled `noob_3moves` | `start=20001 -rounds 28000` |

The FEN-overlap check compares the final positions of `8moves_v3.pgn` (board, side to move, castling, en passant) with the positions of `noob_3moves.epd`, and the harness reruns it (audit v3.3 §9.5). The audit also records that some noob start positions overlap mid-game positions of `8moves_v3` (1,388 at ply 6, 7 at ply 10, 1 at ply 14); starting positions are disjoint, so the partition is unaffected (audit v3.3 changelog V33-7).

**Where A1-rev1 is recorded.** The canonical text is only in the local `bench/benchmark-audit-v3.3.md`; it is not committed to the repository. `[[PENDING: committed path of A1-rev1 text]]`. A machine counterpart (`registration.py`, `docs/research/harness-registration.md`) exists on the unmerged branch `cursor/bench-harness-v1-158b`. At the pinned harness commit, `registration.py` sets `CONFIRMATORY_FAMILY_SIZE = 8` and `ALPHA_I = 0.05/8`, with `SEQUENTIAL_TOST_FAMILY = (H2, H3, H5, H7)` and `H5_PROTOCOL_ALPHA = ALPHA_I`; `harness-registration.md` states A1.6 and says not to use a /4 alpha. The machine registration therefore agrees with A1.6 (repo `tools/benchmark/harness/registration.py`, `docs/research/harness-registration.md` @ the pinned harness commit).

**Truncation output name.** At the pinned harness commit the harness writes the truncation result as `ci_98_75_information_only` with `pass_rule: false` and `decision: "inconclusive"`, which matches A1.2 (repo `tools/benchmark/harness/match.py` @ the pinned harness commit). How the verdict is decided, including the role of fastchess's own stop, is set out in the next paragraph.

**How the H5 verdict is decided.** The H5 verdict is fastchess's own SPRT stop (H0 or H1), which fastchess decides with an approximate LLR. The harness recomputes the exact pentanomial LLR and records it beside the verdict. Under the rules recorded in audit v3.3 changelog V33-20: a stop that conflicts with the exact LLR (two separate INVALID stop checks, audit v3.3 changelog V33-31: conflicting H0 and H1 stop lines, `sprt_stop_conflict_error`; or a stop on the wrong side of a bound), or a ΔLLR above 0.005 + 6e-4 (from the 2-decimal print), gives INVALID, and so does a NaN or ±inf LLR; a continue at the cap is inconclusive. The wrong-side check and the ΔLLR check share the reason string `sprt_llr_disagreement_error`, so the string alone does not tell them apart; splitting the two reason strings is planned for the pre-H5 harness batch (audit v3.3 changelog V33-31, V33-34). Under the ordering recorded in audit v3.3 changelog V33-22, the stop-vs-exact-LLR, ΔLLR and NaN/inf checks run before the cap branch, and any fastchess stop line at the cap is INVALID (`sprt_stop_at_cap_error`). A run that ends below the cap without a stop is INVALID. These later tolerance rules replace the earlier 1e-3 flag (audit v3.3 changelog V33-18) and are re-verified at the H5 commit. Open harness finding F3 (audit v3.3 changelog V33-25): a genuine crossing on the final pair can be marked INVALID by the "any stop at the cap" rule, which is conservative; F3 is open. This rule replaces the earlier arrangement, in which the harness decided the outcome from its own recomputed LLR: fastchess's approximate LLR can stop up to about 6e-4 past a bound, at a point where the exact value would read as "continue", and such a run was then recorded as `sprt_continue`, neither an accept nor inconclusive. A run that ends at the `-rounds` cap without a stop prints no SPRT message: in fastchess `v1.8.3-alpha` (`d7b47e8`), `match_count_++` runs after `updateSprtStatus` (`app/src/matchmaking/tournament/roundrobin/roundrobin.cpp` L133–135), so the condition `match_count_ == final_matchcount_` at L152 is never true when that function runs (audit v3.3 changelog V33-18, V33-20, V33-22; repo `tools/benchmark/harness/match.py` `resolve_sprt_verdict`, `parse_fastchess_sprt` at the pinned harness commit).

### 7.5 One build, no game-based selection

Before any H5 game, the single H5 binary and configuration are recorded as `git_commit` plus `param_hash` in the judging manifest. The ship/merge decision is the H5 outcome only; the exploratory nElo test is information and cannot override it. The H5 build is selected only by the rule in A1-rev1 A1.4, on validation loss; there is no seed sweep, and the candidates are the two ρ fits. Any choice that used game results is disclosed, and if k > 1 builds are screened by games before H5, every confirmatory α_i becomes α_i/k (audit v3.3 §9.2 "One-build rule"; A1-rev1 A1.4). The placeholder state of the build record is in §2.2.

### 7.6 Power, expected length and truncation

Registered H5 (logistic Elo): ≈94.7% at +10 logistic Elo (provisional σ_pg at T=30, 20k cap); P(H1) ≈32% at +5 logistic Elo; final power recomputed at the measured σ_pg and final rounds. (amendment A3.1)

The generating pentanomial is the symmetrised Level 1 Exp 0 gate (σ_pg ≈ 0.50, measured at `T=30`); σ at `T=0` is not measured yet.

**How to read a null result.** At a true gain of +5 logistic Elo, the registered H5 test (logistic Elo [0, 10], α = 0.00625, β = 0.05, 20,000-round cap, shape L1, σ_pg 0.5025, Level 1, provisional T = 30) accepts H₁ with probability 0.3243 ± 0.0015, accepts H₀ with probability 0.5790 ± 0.0016, and is undecided with probability 0.0967 ± 0.0009. So accepting H₀ is the single most likely outcome even when the true gain is +5 logistic Elo. At smaller true gains the probability that H5 accepts H₁ is lower: 0.0609 ± 0.0008 at +2.5, 0.0881 ± 0.0009 at +3 and 0.0158 ± 0.0004 at +1 (logistic Elo, same test, σ_pg and Level).

Accepting H₀ therefore supports only "the gain is below about +10 Elo". It does not show "no gain" and does not show that tuning does not help. A null result is reported together with the registered H5 power statement above (audit v3.3 §9.2).

**Scope of H5.** H5 tests Level 1, Nabla self-play, tuned versus baseline, at `nodes=1000000000`, T = 0, on one book. It says nothing about Level 0 or Level 2 (those are H2 and H3, or untested), about clocked play, or about other opponents (the opponent ladder in §9.3 is not filled yet).

**H5 expected length (provisional).** Registered H5 test (logistic Elo [0, 10], α = 0.00625, β = 0.05), registered simulator, R = 100,000 runs per point, LLR checked after every pair, shape L1 (σ_pg 0.5025, Level 1, provisional T = 30). Lengths are in games. "P(cap)" is the probability of reaching the registered cap of 20,000 rounds = 40,000 games.

| True logistic Elo | Uncapped mean ± SE (P-10) | Uncapped p90 ± SE (P-10) | P(cap) ± SE (P-10) | Capped mean ± SE (P-4) | Capped p90 ± SE (P-4) |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 7,210 ± 18 | 14,344 ± 51 | 0.0014 ± 0.0001 | 7,206 ± 18 | 14,274 ± 58 |
| +5 | 18,617 ± 51 | 39,652 ± 149 | 0.0978 ± 0.0009 | 16,975 ± 38 | 39,492 ± 135 † |
| +10 | 11,357 ± 21 | 20,176 ± 59 | 0.0040 ± 0.0002 | 11,322 ± 21 | 20,196 ± 57 |

† The +5 capped p90 (P-4: 39,492 ± 135 games): use with care; about 9.7–9.9% of runs hit the cap. P(cap) at +5 is 0.0967 ± 0.0009 in P-4's run, 0.0978 ± 0.0009 in P-10's run and 0.0986 ± 0.0009 in an independent re-run (stats-provenance P-4); all three runs agree within 1.5 SE. If P(cap) reached 10%, the capped p90 would sit at exactly 40,000 games, so the capped p90 is sensitive to the cap. For a length forecast use P-10's uncapped p90 (39,652 ± 149 games at shape L1).

P-4 also gives capped lengths at other true logistic Elo (same test, shape L1, σ_pg 0.5025, Level 1): mean 8,737 ± 22 / 11,871 ± 30 / 13,100 ± 33 / 4,107 ± 5 and p90 18,068 ± 75 / 26,220 ± 93 / 29,754 ± 116 / 6,076 ± 12 games at +1 / +2.5 / +3 / +20.

Across gate shapes (P-10, uncapped): at +5 logistic Elo the uncapped mean is 13,018 ± 36 (shape L0, σ_pg 0.4198), 15,269 ± 42 (shape L2, σ_pg 0.4555) and 18,617 ± 51 (shape L1, σ_pg 0.5025) games. The table will be recomputed once σ at `T=0` is measured (stats-provenance P-4 "Length SEs", P-4 "+5 capped p90" caveat, P-10).


**Small σ_pg.** If σ_pg is near 0 because the two builds play identically, the true Elo is 0 and H5 crosses the H₀ bound after about 103 pairs (206 games). Such a result says nothing about the tuning (stats-provenance P-12; audit v3.3 changelog V33-21).

Why the 98.75% CI cannot be a pass rule: in a fixed-n simulation at exactly 20,000 pairs, with the Level 1 gate pentanomial, logistic LLR and α = 0.00625, β = 0.05 (this ignores early stops):

| True logistic Elo | SPRT accepts H₁ by the cap (final LLR only) | Undecided | Undecided and 98.75% CI lower bound > 0 |
| ---: | ---: | ---: | ---: |
| 0 | 0.0002 | 0.009 | 0.006 |
| +5 | 0.19 | 0.51 | 0.45 |
| +10 | 0.98 | 0.02 | 0.02 |

(20,000 simulations, so the standard error is at most 0.0036, i.e. 0.5/√20,000; the 0.0002 at 0 is 4 of 20,000 runs, 95% upper bound about 0.0005.) Method: pentanomial pairs drawn from the symmetrised Level 1 gate pentanomial, evaluated with the logistic LLR at a fixed sample of 20,000 pairs (no early stops), repeated 20,000 times (audit v3.3 §9.2 "H5 truncation"; V32-3; stats-provenance P-6, audit V33-12). The column "SPRT accepts H₁ by the cap" uses the final LLR only and ignores early stops and the lower bound. Its 0.19 at +5 and 0.98 at +10 are therefore not comparable with the sequential test (registered H5 test: logistic Elo [0, 10], α = 0.00625, β = 0.05, 20,000-round cap, shape L1, σ_pg 0.5025, Level 1, provisional T = 30: P(H1) 0.3243 ± 0.0015 at +5 and power 0.9474 ± 0.0007 at +10 logistic Elo). A "lower bound > 0" fallback would turn about 45 in 100 runs at +5 into passes, which would test "gain > 0" rather than the registered [0, 10] SPRT (audit v3.3 §9.2 "H5 truncation"). The regenerated simulation gives 45.2% ± 0.35 pp (of all runs) for "undecided and 98.75% CI lower bound > 0" at +5 (stats-provenance P-6; audit v3.3 changelog V33-14); and about 89% of undecided runs have CI > 0 (audit v3.3 changelog V32-3).

### 7.7 Exploratory nElo track (information only)

| Item | Value |
| --- | --- |
| Bounds | nElo [0, 5], `model=normalized` |
| α = β | 0.05 only |
| Dropped | exploratory run at α = 0.00625 (p90 for the midpoint about 152k games, 76k pairs, far beyond one book) |
| Expected games | Wald 25,591 at H0 and H1; midpoint 41,861; Monte Carlo H1 mean about 27.8k, quoted as ≈ 26–28k |
| Truncation | fixed at 28,000 rounds (A1-rev1). The exploratory test runs at Level 1, the same as H5 (audit v3.3 §9.5 exploratory command, `option.Level=1` for both engines, `-rounds 28000`). P(H1) of the exploratory nElo [0, 5] test (α = β = 0.05, 28,000-round cap) at true +5 logistic Elo, direct Monte Carlo cross-check: 0.8743 ± 0.0023 (shape L1, σ_pg 0.5025), 0.9293 ± 0.0018 (shape L2, σ_pg 0.4555), 0.9611 ± 0.0014 (shape L0, σ_pg 0.4198), provisional T = 30 gate shapes. The nElo-unit grid gives P(H1) 0.8812 at 5 nElo (analytic, no SE, grid accuracy ±0.01). Information only; not a confirmatory claim. |
| Book | shuffled `noob_3moves`, `start=20001 -rounds 28000` (audit v3.3 §9.5) |

(audit v3.3 §9.2 "Exploratory nElo", A1-rev1 A1.7, V31-9). It cannot ship a change (audit v3.3 §9.7). Audit v3.3 is corrected per its changelog V33-8: the exploratory track always uses `noob_3moves`.

### 7.8 Variance re-measurement and diagnostics

Before the H5 cap is locked (audit v3.3 §9.6, A1.3):

1. Run ≥ 500 reverse pairs, tuned vs baseline, `T=0`, `nodes=1000000000` (never reached at Level 1), Level 1, on openings 34,201–34,700 of the shuffled `8moves_v3`, excluded from H5 by index. Recompute the H5 p90 at the measured σ. Amendment A3.2 replaces the earlier rule (raise `-rounds` to ⌈p90/2⌉ if p90 > 40,000 games) with: **rounds = min(34,200, max(20,000, ⌈1.10 × corrected p90⌉)), where corrected p90 = 19,826 × (σ_pg/0.5025)² rounds, the P-10 L1 anchor scaled to the measured σ_pg (anchor 39,652 ± 149 games = 19,826 ± 75 rounds at σ_pg 0.5025)**. The 1.10 margin covers noise in the σ_pg estimate (about 1.6σ one-sided at 500 pairs), not model bias (amendment A3.2, heading "recompute_h5_p90 anchor and margin", "Rule" line; stats-provenance P-15). The 34,200-round cap binds at σ_pg ≥ 0.6293; for 0.6293 ≤ σ_pg < 0.65 the effective margin is below 1.10, falling toward 1.031 as σ_pg approaches 0.65 from below; at σ_pg ≥ 0.65 the stop rule applies and H5 does not run (amendment A3 erratum 2, item 2 "Cap truncation of the margin (A3.2)"). Stop rule of A3.2 (heading "recompute_h5_p90 anchor and margin", "Unchanged: σ stop rule" line): stop and report if σ_pg ≥ 0.65 or p90 > 34,200 rounds. At σ_pg 0.5025 the rule gives 21,809 rounds (amendment A3.2, heading "recompute_h5_p90 anchor and margin", "Reference point at σ_pg = 0.5025" line). Any σ_pg output produced before amendment A3, or before the X1 and G-B harness fixes are cleared, is void and is never used to set N (amendment A3.3). (A1-rev1 A1.3, A1.7; audit v3.3 §9.5, §9.6 item 1; amendment A3.2, heading "recompute_h5_p90 anchor and margin", "Rule" line).
2. **A-vs-A′ (active-perturbation check):** change one `Param_*` by the perturbation selected by the Amendment A2 pre-check and committed in `a2_result.json`: `Param_mu_n` +3 milli (`--param Param_mu_n --perturb-milli 3`, `--min-move-diff-frac 0.02`). The smallest UCI step (1e-3 in pawn units) is not used, because a perturbation that size cannot pass the check (amendment A2). Pass iff at least 2 pentanomial bins are occupied, `σ_pg` > 0 and the LLR is finite. It is an active-perturbation check: it shows only that the tweak changes play, not that H5 can detect a gain (audit v3.3 changelog V33-26). (Amendment A2 §9 item 9 calls the A′ game result "the sensitivity evidence"; audit V33-26 supersedes that; amendment A2 erratum 1 withdraws that clause: the A′ game result is itself an active-perturbation check.)
3. **A-vs-A, identical engines:** all pairs must fall in the ½ bin (score 0.5); any deviation indicates non-determinism and the setup is not used for SPRT.

**Harness status of the A-vs-A′ active-perturbation check (item 2).** At the pinned harness commit, A-vs-A′ is implemented with `--param` and `--perturb-milli` both required (no default). The |Δ| = 1 rule held at `124147f`; under Amendment A2 the perturbation must match the selection committed in `a2_result.json` (`Param_mu_n`, +3 milli), and `validate-ava-prime` also requires `--min-move-diff-frac` (audit v3.3 changelog V33-15, V33-17; repo `tools/benchmark/run_harness.py` @ the pinned harness commit; `tools/benchmark/HARNESS.md` @ the pinned harness commit example `validate-ava-prime --param Param_mu_n --perturb-milli 3 --min-move-diff-frac 0.02 --expected-harness-sha $(git rev-parse HEAD)`; earlier V33-10 text). Three leftovers remain at the pinned harness commit:

- `--rounds` still defaults to 150 (`run_harness.py`), so a run that does not set it uses 150 rounds, not the up-to-20,000 rounds of item 2.
- The committed `benchmarks/harness/validate_ava_prime_L1.json` is a χ→0 stand-in (`stand_in: true`, `not_for_N: true`).
- `config.py` still has the unused `AVA_PRIME_PERTURB_MILLI = 351` (and `AVA_PRIME_PARAM = "chi"`).

> **Warning: stand-in σ files.** The harness branch contains `benchmarks/harness/sigma_pg_L0.json` (σ_pg 0.2493 = √(2·0.031081), marked `stand_in: true` and `not_for_N: true`, χ 350→0 at Level 0) and `benchmarks/harness/validate_ava_prime_L1.json` (σ_pg 0.3775, perturbation χ→0). These files are tooling checks, not the H5 σ. `recompute-h5-p90` refuses them (`run_harness.py`). They are not the Exp 0 value of about 0.50 used in §7.6, and N scales as σ² (repo `benchmarks/harness/sigma_pg_L0.json`, `benchmarks/harness/validate_ava_prime_L1.json` @ the pinned harness commit).

## 8. Search-envelope gate

Rule: no Elo gain by searching beyond Levels 0/1/2; tuning changes `Param_*` (and registered ablations) only (audit v3.3 §9.1; PROJECT.md "Thesis").

### 8.1 What the gate checks

The gate is **structural**. The audit's first draft proposed a ±% node tolerance; it was rejected, and the ±% rule was replaced, because a coefficient change legitimately moves node counts, 16 bench FENs are a small and atypical sample, and `max_pv_ply` is not `seldepth` (audit v1 §9.1 items 3–4; audit v3.3 §9.1 item 7 "no ±1% node fail"). Current checks (audit v3.3 §9.1):

1. Same binary; only `Param_*` differ from the baseline. Diff-check `select.rs` and the UCI time/nodes code.
2. Primary track passes `nodes=1000000000` and no `tc=` (nodes-only, A1-rev1 A1.5). Because `go nodes` takes precedence over the clock, this is the structurally unbounded path. Any forfeit or L2→L1 demotion invalidates the whole run.
3. `budget_exhausted` must be false on every decision. fastchess PGNs do not store the UCI info string, so a machine-readable per-move log is required, recording `{fen, nodes, seldepth, budget_exhausted, level}`.
4. Post-hoc, replay at least 1,000 logged positions with `go nodes 1000000000` and assert `budget_exhausted == false` and `seldepth` within the caps.
5. `seldepth` ≤ 2 at L0 (field plus one check extension) and ≤ `Q_HARD_PLY` = 32 at L1 and L2.
6. At Level 2, the demotion to Level 1 when `my_time < LOW_TIME_MS` (100 ms) must not fire. With no clock sent, the engine is not given a remaining time; the check is made after the run from telemetry.
7. Nodes and `seldepth` are logged for information; there is no ±1% node fail.

**The judged binary is not the `main` binary.** The harness branch at the pinned harness commit adds 29 lines to `crates/nabla-uci/src/main.rs` compared with `dae48eb`: a `Telemetry` check option that prints an `info string nabla_telemetry …` line after each decision. The patch is additive only: the line is computed after `decide()` and nothing in `nabla-core` is touched (`git diff dae48eb the pinned harness commit -- crates`: 29 lines added, 0 removed, all in `crates/nabla-uci/src/main.rs`; nothing under `crates/` changed between `ede334b` and the pinned harness commit). The harness's own check supports this: `benchmarks/harness/telemetry_bit_identity.json` reports `bit_identical: true` over 16 FENs × L0/L1/L2 (repo `benchmarks/harness/telemetry_bit_identity.json` @ the pinned harness commit). The v0.1 build (`4b32220`/`dae48eb`) and the judged build therefore differ by this logging patch. The baseline and tuned engines in the judged runs are the same judged binary, and differ only in `Param_*`.

**Build freshness.** `_ensure_nabla()` (`run_harness.py`) builds the engine only if `target/release/nabla` is missing, so a stale binary is possible. Build fresh from the pinned SHA with `cargo build -p nabla-uci --release`; the binary SHA256 is written into every PGN tag (repo `tools/benchmark/run_harness.py` `_ensure_nabla` @ the pinned harness commit).

**Clock-only hazard.** With only `tc=10+0.1` and no `nodes=`, the node limit is `(min(10000/30 + 100·3/4, 2000) − 20) × 70`, which is 388 × 70 = **27,160** with the UCI's integer arithmetic, the cap at the first move of a game (later moves have different clocks). That caps Level 2 and can set `budget_exhausted`, which violates the hard rule (audit v3.3 §9.1). The float form is 27,183.

### 8.2 Implementation in the judging harness

`tools/benchmark/harness/structural.py` fails a run on: binary SHA mismatch; non-`Param_*` option drift; wrong Level; `param_hash` outside the allowed set; `seldepth` above 2 at L0 or above 32 at L1/L2 (`SELDEPTH_LIMIT = {0: 2, 1: 32, 2: 32}`); any `budget_exhausted`; and the L2→L1 low-time fallback on the primary track (repo @ the pinned harness commit). `HARNESS.md` requires the post-hoc replay of at least 1,000 positions at `go nodes 1000000000` with zero `budget_exhausted` (repo `tools/benchmark/HARNESS.md` @ the pinned harness commit). The harness code contains no ±% envelope, which is consistent with the audit (audit v3.3 §9.1 item 7).

The per-move log is `<out_dir>/<tag>.moves.jsonl`, plus `<tag>.llr.jsonl` for the LLR trace. Each row has engine, position, level, `param_hash`, evaluations, nodes, `seldepth`, `budget_exhausted` and bestmove. The replay check, `replay_budget_check`, takes the **first** 1,000 unique logged positions in log order, which are the opening plies of the earliest games; it is not a random or stratified sample across the run (repo `tools/benchmark/harness/match.py` `replay_budget_check` @ the pinned harness commit). It re-searches each with `go nodes 1000000000`, and requires `budget_exhausted` to be false on every one. At the pinned harness commit the replay is run **separately for each engine**, baseline and tuned: each replay uses that engine's own logged positions (`engine_name`) and that engine's `Param_*` options, and the combined result passes only if both pass (repo `tools/benchmark/harness/match.py` `replay_budget_check` and its callers @ the pinned harness commit; repo `docs/research/harness-registration.md` @ the pinned harness commit, "≥1,000 positions per engine").

The L0 `seldepth` ≤ 2 bound has not been independently re-verified.

## 9. Tuned versus baseline results

**None of the H5 results exist yet.** One earlier run exists: the A-vs-A′ active-perturbation check at `ec0e78d` (σ_pg 0.3253 [0.325312], LLR −0.0532; 35 of 1500 moves differ). It is an active-perturbation check and does not fill any slot in this section (audit v3.3 changelog V33-26). (Amendment A2 §9 item 9 calls the A′ game result "the sensitivity evidence"; audit V33-26 supersedes that; amendment A2 erratum 1 withdraws that clause: the A′ game result is itself an active-perturbation check.) The §9 values arrive after the Stage A tuning fit and the H5 run. Do not fill a slot with a value that did not come from the registered procedure of §7.

### 9.1 Build record

| Item | Value |
| --- | --- |
| H5 baseline | Nabla Level 1 at the default coefficients, `param_hash` c3deee9880eb64dc (brief §6; repo `README.md` @ dae48eb) |
| H5 tuned build `git_commit` | `[[PENDING: git commit of the tuned build, recorded before the first H5 game]]` |
| H5 tuned build `param_hash` | `[[PENDING: param_hash of the tuned build]]` |
| Selection rule outcome (A1-rev1 A1.4) | `[[PENDING: chosen ρ ∈ {1e-4, 1e-3}]]`; `[[PENDING: full-validation-split f64 loss for ρ = 1e-4 and for ρ = 1e-3, and their relative difference]]`; `[[PENDING: tie yes/no (relative difference < 1e-3)]]` |
| T-a, T-b, T-c, T-sat, T-edge status for fit 1 (both ρ) and fit 2 | `[[PENDING: trip status per trigger and fit]]` |
| Project lead clearance amendment, if a trip was cleared | `[[PENDING: dated amendment naming the build, if any]]` |
| T-edge and soft-flag status of the chosen build; Φ readouts for both ρ if the tie rule picks ρ = 1e-3 | `[[PENDING: reported with the H5 result]]` |
| Number of builds screened by games (k) | `[[PENDING: k; confirmatory α_i becomes α_i/k if k > 1]]` |
| Binary SHA256, fastchess version, book SHA256 | `[[PENDING: values recorded in the judging manifest]]` |
| Host (CPU, OS, cores), concurrency | `[[PENDING: host used for the judging runs]]` |

### 9.2 Primary result (H5)

| Quantity | Value |
| --- | --- |
| Tuned vs baseline Elo (logistic), 95% CI, games | `[[PENDING: tuned vs baseline Elo, 95% CI, games]]` |
| SPRT outcome at α = 0.00625, β = 0.05 | `[[PENDING: accept H₁ / accept H₀ / inconclusive at cap]]` |
| Rounds played and final LLR | `[[PENDING: rounds, LLR, bounds]]` |
| Pentanomial counts | `[[PENDING: pair counts for the five outcomes]]` |
| 98.75% pentanomial CI (reporting only, not a pass rule) | `[[PENDING: 98.75% CI]]` |
| Time forfeits and L2→L1 demotions | `[[PENDING: time-forfeit count and opening indices; L2→L1 demotion count; both must be 0 for a valid run (A1-rev1 A1.5)]]` |

### 9.3 Supporting measurements

| Quantity | Value |
| --- | --- |
| Measured `σ_pg` at `T=0` (≥ 500 pairs, openings 34,201–34,700) | `[[PENDING: σ_pg and pentanomial]]` |
| Recomputed H5 p90 at measured σ; H5 rounds from the A3.2 rule, rounds = min(34,200, max(20,000, ⌈1.10 × corrected p90⌉)), with corrected p90 = 19,826 × (σ_pg/0.5025)² rounds, the P-10 L1 anchor scaled to the measured σ_pg; stop and report if σ_pg ≥ 0.65 or p90 > 34,200 rounds (amendment A3.2, heading "recompute_h5_p90 anchor and margin", "Unchanged: σ stop rule" line) | `[[PENDING: p90 in rounds; stop-and-report: yes/no]]` |
| A-vs-A′ (active-perturbation check) | `[[PENDING: occupied bins, σ_pg, LLR finite: pass/fail; parameter perturbed]]` |
| A-vs-A identical engines | `[[PENDING: all pairs in the ½ bin: yes/no]]` |
| Exploratory nElo [0, 5], α = β = 0.05, second book | `[[PENDING: nElo, 95% CI, games, outcome]]` (information only; cannot override H5) |
| Structural gate result | `[[PENDING: pass/fail per check of §8.1]]` |
| Post-hoc replay of ≥ 1,000 positions | `[[PENDING: positions replayed, any budget_exhausted]]` |
| `seldepth` maximum by level | `[[PENDING: L0, L1, L2]]` |
| Opponent ladder at fixed nodes (not pinned in Ordo) | `[[PENDING: tuned vs baseline vs Stockfish fixed-node, PeSTO, Maia]]` |

Wording rules for the results: a gain is described as confirmed only if H5 accepts H₁. A smaller effect seen only in the exploratory track is reported with its CI and is not called a confirmed gain (A1.1). An inconclusive run is reported as inconclusive (A1.2). The H5 verdict is fastchess's own SPRT stop (H0 or H1); a run that reaches the 20,000-round cap without a stop is inconclusive, and a run that ends below the cap without a stop is INVALID. A stop that conflicts with the exact LLR, a ΔLLR above 0.005 + 6e-4, or a NaN or ±inf LLR gives INVALID, and any fastchess stop line at the cap is INVALID (§7.4, "How the H5 verdict is decided"; audit v3.3 changelog V33-18, V33-20, V33-22).

## 10. Reproducibility

### 10.1 What is and is not in the repository

| Artifact | Status |
| --- | --- |
| Summary JSON, Ordo CSV/TXT, figures | committed under `benchmarks/results/` and `benchmarks/figures/` (audit v1 §6.1) |
| `benchmarks/results/manifest.json` | commit `4b32220…`, generated 2026-11-21T06:36:04 UTC; it records `concurrency: 3`, `adjudication: none`, `time_control_main: 10+0.1`, `time_control_gate: 4+0.04`, `base_seed: 20261121` (repo @ dae48eb; committed in `9ee84ca`) |
| **Raw PGNs**, fastchess logs, `anchors.csv`, combined pool PGN | under `benchmarks/raw/`, which is **gitignored** (`/benchmarks/raw` in `.gitignore`); no PGN game file is committed (repo `.gitignore` @ dae48eb) |
| Judging-harness artifacts and PGNs | gitignored on `cursor/bench-harness-v1-158b`: `/benchmarks/harness/artifacts/`, `/**/*.pgn`, `*.pgn.zst`, logs, moves jsonl (repo `.gitignore` @ the pinned harness commit) |
| **Opening books** (`8moves_v3.pgn`, `noob_3moves.epd`) | **not committed**; downloaded into the gitignored `tools/bench-bin/`. Their SHA256 values are locked in `tools/benchmark/hashes.lock.json` on `cursor/bench-harness-v1-158b` (repo @ the pinned harness commit) and listed in §10.2 |
| Engine and net binaries (Stockfish, fastchess, Ordo, Maia nets) | `tools/bench-bin/`, gitignored; fetched by URL. The v0.1 provisioner pinned no SHA256 for the Maia nets (audit v1 §6.1) |
| PGN archive | The protocol says PGNs and fastchess logs "are archived and deposited (for example on Zenodo) at submission" (repo `docs/research/hypotheses-and-protocol.md` §10 @ dae48eb). `[[PENDING: PGN archive location or DOI for the v0.1 pool and for the judging runs]]` Planned pre-H5 gate (open, not in force at the σ-run commit `2f43f56`): from phase 3 on, every run's PGN zst (the σ run, H5, re-ladders) is exported to the studio store with its sha256 and size recorded in the result JSON, whatever the file size (audit v3.3 changelog V33-32, V33-33, V33-34). |

As a consequence, a third party can re-plot and recompute the head-to-head, Wilson and Holm statistics from the committed JSON, but cannot re-run Ordo, re-derive pentanomial bins from games, or audit terminations and node comments without the raw tree or a full replay (audit v1 §6.1). A full replay of the Stockfish matches is not bit-reproducible (§3.1).

### 10.2 Hashes and checksums

| Item | Value | Source |
| --- | --- | --- |
| Recorded commit for the v0.1 results (engine source only, see §0) | `4b32220ce634c48c9d25bfadd22a066dbfd77a47` | audit v1 header; repo manifest @ dae48eb |
| Code HEAD audited | `dae48eb5c862bf77e17e297e9a24b1343dd13b4c` | audit v3.3 header |
| Default parameter hash (FNV-1a 64-bit over canonical `name=value`) | `c3deee9880eb64dc` | brief §6; repo `crates/nabla-core/src/params.rs` @ dae48eb |
| `8moves_v3.pgn` SHA256 | `5835239f88cc2c7511b177c32392a69f3ede21819cf0616f80a7f907cd21d17e` | audit v3.3 §3 |
| `noob_3moves.epd` SHA256 | `2011193b4854e9a8cfdc05312ca2dbaffa6ceae3abbdee20e2ead2a18a603347` | audit v3.3 §3 |
| maia-1100 SHA256 | `e1cf1cd0c96b8a4fa6a275f4b9fd54ed1ffebf9fe44641b9fceded310e9619c4` | audit v3.3 §3 |
| maia-1500 SHA256 | `35ab6f20421d59e1df3b17c5a5016947af4c6761368ef84044a9a9c7619a9a00` | audit v3.3 §3 |
| maia-1900 SHA256 | `e2f565f42d7cd9f122557e6dc4eb84e5bbaedceda1d404dc485d3611c7c97a12` | audit v3.3 §3 |
| `nabla` binary SHA256 (audit host rebuild, rustc 1.100.1, Linux) | `4c53a6a45a31c7edfae64a9ac7caf88a34160456546dea79f50ac8d76bc38a02` | audit v2 header |
| `nabla bench` checksums L0 / L1 / L2 | `6a47b1a12c5224eb` / `df8495f55e672e45` / `8bd5497f52f9efa6` | audit v3.3 §2 |
| `nabla` binary SHA256 for the v0.1 measurement itself | **does not exist.** The manifest records the commit, OS/CPU, concurrency, time controls, seed and tool version strings, but no binary hash and no dirty flag. The v0.1 measurement is identified by commit only; the rebuild hash above is not a pinned v0.1 binary | repo `benchmarks/results/manifest.json` @ dae48eb |
| fastchess (Linux harness binary) SHA256 | `091bf93dcf08e15d14b77bc2374d0a423982b32200e8add69f17bace3a34b31f` | `tools/benchmark/hashes.lock.json` @ the pinned harness commit |
| Stockfish (Linux harness binary) SHA256 | `0f83d24cc46d2c66c60f16001af5444873bc112b7d028594513426894c12da19` | `tools/benchmark/hashes.lock.json` @ the pinned harness commit |
| Ordo (Linux harness binary) SHA256 | `b632a50499534c543591608e571a8f997420186311bfc2122986ae4ce9b02c2b` | `tools/benchmark/hashes.lock.json` @ the pinned harness commit |
| lc0 | no hash (source build, Eigen backend) | `tools/benchmark/hashes.lock.json` @ the pinned harness commit |
| shuffled `8moves_v3.pgn.shuf` SHA256 (seed 20261208) | `0a6876c64275bb3127ca5880e357c9cdaca32bfccb8b22ce2c688d0117ac2115` | `tools/benchmark/harness/book_shuffle.lock.json` @ the pinned harness commit |
| shuffled `noob_3moves.epd.shuf` SHA256 (seed 20261208) | `f3194cdd0521a900a7af68a83d82b6c14cd46ce603e1f202dfe038f6eea14ab8` | `tools/benchmark/harness/book_shuffle.lock.json` @ the pinned harness commit |

The fastchess, Stockfish and Ordo hashes are for the Linux binaries of the judging harness. They are not the Windows binaries used for v0.1 (the v0.1 fastchess is `windows-latest 20261107-d7b47e8`).

The audit downloaded the Maia nets and books to compute the SHA256 values. Those values, the live bench timings and the 48/48 WASM parity on the audit's host have not been independently re-verified here. The bench checksums and the parameter hash equal the committed `exp8_perf.json` (repo `benchmarks/results/exp8_perf.json` @ dae48eb). The 34,700 openings in `8moves_v3` are 34,700 distinct move sequences, and `noob_3moves` has 150,932 distinct lines and 150,932 distinct 4-field FENs, counted on the hash-verified books (the source books with the SHA256 values in the table above). The harness asserts that the number of unique starting FENs equals the number of pairs (audit v3.3 §9.3).

**Regenerating the shuffled books.** Recipe (repo `tools/benchmark/harness/book.py` and `tools/benchmark/harness/book_shuffle.lock.json` @ the pinned harness commit):

1. Read the source book in text mode (universal newlines).
2. Compute the permutation with `random.Random(20261208).shuffle(list(range(n)))`, where `n` is the number of games (PGN) or lines (EPD).
3. `8moves_v3.pgn`: split the text at `[Event "`; write each game as `strip()+"\n"`, with games separated by `"\n\n"`.
4. `noob_3moves.epd`: join the lines with `"\n"` and add one final `"\n"`.
5. Write the output with LF line endings.

The distributed `8moves_v3.pgn` uses CRLF line endings: it has 416,400 CR bytes and is 8,037,438 bytes, SHA256 `5835239f…d17e`. The shuffled file is LF and 7,655,736 bytes. The source hash is the hash of the byte-exact distributed file, so an `autocrlf` checkout or a CRLF→LF conversion of the source changes the source hash, and the lock script's check rejects it (repo `tools/benchmark/harness/book_shuffle.lock.json` @ the pinned harness commit). The regenerated files match the shuffled hashes in the table above, including the 8moves `order_sha256` `2b4e4d54…2d22` in `tools/benchmark/harness/book_shuffle.lock.json` @ the pinned harness commit.

**Host, toolchain and opponents for the judged runs.** The harness is listed only as "Linux": the host CPU, OS, core count and Python version are not recorded. `Cargo.toml` declares `rust-version = "1.97"` and there is no `rust-toolchain` file, whereas v0.1 used rustc 1.100.0 and the audit rebuild used rustc 1.100.1 (repo `Cargo.toml` @ the pinned harness commit; audit v2 header). Nodes-only results should not depend on hardware. The support available is that the bench checksums `6a47b1a12c5224eb` / `df8495f55e672e45` / `8bd5497f52f9efa6` and the parameter hash equal the values of the Windows run when run on a Linux host (§5.4). Cross-CPU bit-identity of full games has not been tested.

fastchess tag `v1.8.3-alpha` is commit `d7b47e8` (`d7b47e8dec6b564aaf4cbb2922ab37e6c6761e75`; a lightweight tag, so the commit SHA is the pin) (stats-provenance P-8, audit V33-12), so the Linux harness release and the v0.1 Windows build are the same fastchess source. The commit `d7b47e8` appears in the `fastchess_version` field of harness result files, `"fastchess alpha 1.8.3 compiled for ubuntu-22.04 20261107-d7b47e8 (CI)"` (repo `benchmarks/harness/det_L0.json` and other `benchmarks/harness/*.json` @ the pinned harness commit); `hashes.lock.json` `notes.fastchess_tag` records only that upstream publishes 1.8.3 as tag `v1.8.3-alpha`.

**lc0 and Maia.** `hashes.lock.json` disagrees with itself: `notes.lc0` says lc0 0.32.1 has no Linux binary and that the source build on the harness VM failed (no BLAS/OpenCL/CUDA), and that "Maia match controls need a host with OpenBLAS"; its `versions.lc0` line says "built from tagged source, Eigen backend". Until this is resolved, the Maia controls in the opponent ladder (§9.3) cannot be assumed to run on the pinned host (repo `tools/benchmark/hashes.lock.json` @ the pinned harness commit).

Every future PGN must carry `param_hash`, binary SHA256, fastchess version and book SHA256 (audit v3.3 §5–6, C10).

### 10.3 Commands

Build and bench (repo `README.md` and `AGENTS.md` @ dae48eb):

```sh
cargo build --release
cargo test --release
cargo run --release -- bench          # or: ./target/release/nabla bench
```

`nabla bench` prints `Parameter hash : …` and the per-level checksums (repo `crates/nabla-uci` @ dae48eb; audit v3.3 §2).

v0.1 suite, as documented in the README (repo `README.md` @ dae48eb):

```sh
python tools/benchmark/provision.py
python tools/benchmark/run_suite.py
python tools/benchmark/plot_results.py
```

These work on Windows only: `provision.py` downloads Windows `.exe` archives and `run_suite.py` hard-codes `*.exe` paths (audit v1 §2.1 "Blocked in practice on non-Windows hosts"). The claim that one command reproduces the suite on any host is rated overstated (audit v1 §7 row 26).

Judging harness (Linux) (repo `tools/benchmark/HARNESS.md` @ the pinned harness commit):

```sh
python3 tools/benchmark/provision_linux.py
python3 tools/benchmark/run_harness.py shuffle-book
python3 tools/benchmark/run_harness.py validate-determinism --levels 0,1,2
python3 tools/benchmark/run_harness.py measure-sigma-pg --tuned PATH/to/tuned.uci --expected-harness-sha $(git rev-parse HEAD)
python3 tools/benchmark/run_harness.py run-h5 --tuned PATH/to/tuned.uci --expected-harness-sha $(git rev-parse HEAD)
```

At the pinned harness commit, `measure-sigma-pg` and `run-h5` refuse to run without `--tuned PATH`; the option is required and has no default (audit v3.3 changelog V33-10).

The harness also runs `cargo build -p nabla-uci --release` (repo `tools/benchmark/run_harness.py` `_ensure_nabla` @ the pinned harness commit). The harness is on the unmerged branch `cursor/bench-harness-v1-158b`.

Ordo (to re-rate a pool if the PGNs are available):

```sh
ordo -q -W -M -p pool.pgn -m anchors.csv -s 1000
```

(audit v1 §2.4; the suite's full form is in §4.1)

### 10.4 Determinism

| Component | Deterministic? | Evidence |
| --- | --- | --- |
| Nabla `Temperature=0` | yes | argmax with fixed tie-break (audit v1 §6.2) |
| Nabla `Temperature>0` with `Seed` | yes, given (seed, game, hash, ply) | audit v1 §6.2 |
| Native vs WASM | intended bit-identical on the bench set; 48/48 | audit v1 §6.2; audit v3.3 §2 |
| PeSTO baseline | expected | audit v1 §6.2 |
| Maia `nodes=1` | expected for a fixed net and backend | audit v1 §6.2 |
| Stockfish `UCI_Elo` | no | audit v1 §6.2 |
| Opening choice | deterministic given `-srand` | audit v1 §6.2 |

They are consistent with the harness's determinism check, where all pairs fell in the ½ bin (30 pairs per level) (repo `benchmarks/harness/validate_determinism.json` @ the pinned harness commit).

## 11. Known limitations

1. **Anchor scale.** `UCI_Elo` anchors are nominal settings, calibrated by Stockfish at 120+1 and played here at 10+0.1; they are not independently measured CCRL ratings (§3.1; brief §6 weakness 1).
2. **L0 extrapolation.** Nabla-L0's rating is below the 1320 floor, and AB-PeSTO-0, Material-1ply and Random have Ordo errors of 155.7, 155.6 and 169.9 (§3.1, §4.2).
3. **Pinned anchors in the v0.1 ladder.** The four Stockfish ratings were pinned in Ordo. Future ladders will not pin them (§3.1).
4. **Ordo error is game-level.** It is not a pentanomial interval (§4.1).
5. **Sample sizes.** Head-to-head pairings have n = 60–200 games; the suite half-widths (each figure is the pentanomial 95% half-width of one row, (upper − lower)/2) are ±35.0 to ±223.7 Elo over all 29 head-to-head pairings (the 11 rows shown in §5.2 span ±41.8 to ±197.7), ±20.0 to ±155.7 for the ablations, ±67 to ±266 for temperature, and ±64.6 to ±122.3 for all 7 rows involving Stockfish (±65.1–93.4 for the 4 Nabla-versus-Stockfish rows only). Two further head-to-head rows and one temperature row have perfect scores and a half-width clamped to 0. The largest values are clamp artefacts for rows near perfect scores, not estimates (stats-provenance P-9, audit V33-12). The brief's "±40–90" is a typical range, not the full one (brief §6 weakness 2). `χ=0` is underpowered for the registered test (brief §6 weakness 2).
6. **No multiplicity control** across the 29 pool pairings, of which §5.2 shows 11 (§5.1).
7. **Opening diversity and reuse.** The primary pool uses `8moves_v3` only; the second-book check covers 2 of 29 pairings and was played at a different time control (§1.2). Openings were sampled with replacement, and with deterministic `T=0` play repeated openings give duplicate games. For judging, the book is shuffled once and played in order without wrapping (brief §6 weakness 3; audit v3.3 A1.7).
8. **Colour balance.** `-repeat` cancels opening colour bias within pairs, but games per engine are unbalanced across the pool; SF-1900 has 60 games (brief §6 weakness 4).
9. **Host and time-control heterogeneity.** Exp 3, Exp 4 and the book check used 30+0.3 at concurrency 1 because Windows load caused forfeits; one pairing was excluded after time forfeits. The benchmark report records about 43% external CPU load on the Windows host during the 10+0.1 pool (§2.1; brief §6 weakness 5).
10. **Clock-limited Nabla budget in v0.1.** Nabla was limited by the clock-derived node budget (27,160 nodes for the first move of a game; the cap rises as time banks). How often it bound was never measured (§2.1).
11. **Non-deterministic opponents.** Stockfish `UCI_Elo` is stochastic and Maia has network noise and version sensitivity (brief §6 weakness 6; audit v1 §6.2).
12. **Compute mismatch.** Depth-matched is not time-matched; Nabla's cost per node is 8.23 µs (L1) and 8.31 µs (L2), 13.0 µs at L0, against PeSTO-2's about 0.55 µs, which is an order-of-magnitude figure (§3). PeSTO baselines have no contempt and no separate check extension (§3).
13. **Variance inputs are provisional.** `σ_pg` and the draw rates behind the sequential-test budgets were measured at `T=30`, 4+0.04 on 100 pairs per level; judging runs at `T=0` (§7.1).
14. **Power.** Registered H5 test (logistic Elo [0, 10], α = 0.00625, β = 0.05, 20,000-round cap, shape L1, σ_pg 0.5025, Level 1, provisional T = 30): power 0.9474 ± 0.0007 at +10 logistic Elo; P(H1) 0.3243 ± 0.0015 at +5 logistic Elo; final power recomputed at the measured σ_pg and final rounds. Exploratory nElo [0, 5] test (α = β = 0.05, 28,000-round cap), information only: P(H1) at true +4 logistic Elo is 0.7131 ± 0.0032 (shape L1, σ_pg 0.5025), 0.7926 ± 0.0029 (shape L2, σ_pg 0.4555) and 0.8545 ± 0.0025 (shape L0, σ_pg 0.4198), direct Monte Carlo. The two figures differ because the tests differ (hypotheses, α and cap), not because of a units error. The earlier claim that gains below about 4 logistic Elo are effectively undetectable for the exploratory nElo [0, 5] test is not supported (stats-provenance P-11; audit v3.3 changelog V33-21).
15. **Exp 0 size.** The gate ran 200 games per level; the protocol asks for 1,000 (audit v1 §2.2).
16. **Tactics and endgames.** The tactics test is depth-capped for Nabla and PeSTO, not fixed-node; PeSTO-2 has the higher WAC point estimate; endgames are not tablebase-scored (§5.4).
17. **No published uncertainty on the evaluation correlations.** The only intervals available are approximate ones that assume independent positions (§5.4).
18. **No Level 2 per-term ablation matrix** (§5.4).
19. **Reproducibility gaps.** Raw PGNs and books are not in git; the v0.1 provisioner is Windows-only; Maia nets were not hash-pinned in v0.1 (§10.1).
20. **Tuned results are not yet available** (§9).
21. **Pre-registration is in an audit document.** Amendment A1-rev1 (08:52 IST) is not committed to the repository as text; its machine counterpart is on the unmerged branch `cursor/bench-harness-v1-158b` (pinned at the pinned harness commit), where `registration.py` uses `ALPHA_I = 0.05/8` for H2, H3, H5 and H7 (§7.4). `h5_build.json` still holds placeholders (§2.2, §7.4).
22. **Some audit claims are author-reported.** Ordo defaults, live bench timings, 48/48 WASM parity, Maia and book hashes, and fastchess `order=random` semantics have not been independently verified (§4.1, §10.2).

## Sources

- `bench/benchmark-audit-v3.3.md` (ground truth; Amendment A1-rev1, 08:52 IST); `bench/benchmark-audit-v2.md` and `bench/benchmark-audit.md` where v3.3 refers to them.
- `NABLA_BRIEF.md` §5 and §6; `PROJECT.md`.
- `benchmarks/results/*.json` in the repository @ dae48eb (`exp2_elo_pool.json`, `exp3_ablations.json`, `exp8_perf.json`, `manifest.json`).
- `bench/amendment-A2.md` (Amendment A2: A-vs-A′ perturbation) with `bench/amendment-A2-erratum1.md` (Amendment A2, Erratum 1: claim-scope correction); `bench/amendment-A3.md` with `bench/amendment-A3-erratum1.md`, `bench/amendment-A3-erratum2.md`, `bench/amendment-A3-erratum3.md` (Amendment A3: H5 power wording, `recompute_h5_p90` anchor and margin, void pre-A3 σ outputs); `bench/stats-provenance.md` (re-derivation of the statistical figures).
- Harness files on `cursor/bench-harness-v1-158b` @ the pinned harness commit: `tools/benchmark/harness/*`, `tools/benchmark/HARNESS.md`, `tools/benchmark/hashes.lock.json`, `benchmarks/harness/*.json`.
