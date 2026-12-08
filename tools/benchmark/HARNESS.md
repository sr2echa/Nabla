# Nabla benchmark judging harness (v1)

Pentanomial GSPRT match runner, **structural** search gate (not ±% envelopes),
Linux provisioning, book shuffle, and H5 pre-registration. Does **not** replace
`run_suite.py`; it is the judging layer for A/B tests. Binding Evaluator fixes:
N-A…N-F in [`docs/research/harness-registration.md`](../../docs/research/harness-registration.md).

## One command per experiment

| Experiment | Command |
| --- | --- |
| Provision pinned tools | `python3 tools/benchmark/provision_linux.py` |
| GSPRT + structural unit tests | `python3 tools/benchmark/run_harness.py test-gsprt` |
| Telemetry bit-identity | `python3 tools/benchmark/run_harness.py verify-telemetry` |
| Show registration / H5 placeholders | `python3 tools/benchmark/run_harness.py show-registration` |
| Seeded book shuffle (N-D) | `python3 tools/benchmark/run_harness.py shuffle-book` |
| Determinism A-vs-A (N-E i) | `python3 tools/benchmark/run_harness.py validate-determinism --levels 0,1,2` |
| A-vs-A′ Param_* SPRT (N-E ii) | `python3 tools/benchmark/run_harness.py validate-ava-prime --level 1` |
| σ_pg at T=0 ≥500 pairs (N-E iii) | `python3 tools/benchmark/run_harness.py measure-sigma-pg --level 1 --pairs 500` |
| Confirmatory H5 (refuses if placeholder) | `python3 tools/benchmark/run_harness.py run-h5` |

Seeds: `BASE_SEED = BOOK_SHUFFLE_SEED = 20261208`. Every run JSON records
`seed`, `book`, `threads=1`, `hash_mb=16`, `adjudication=none`, `tc`, `nodes`.

## Primary track (N-B)

Both engines always get **`tc=10+0.1 nodes=1000000000`**. Soft clock→node
conversion must not bind. Machine-readable per-move log
(`*.moves.jsonl`) includes `budget_exhausted`; post-hoc replay of ≥1 000
positions asserts zero exhaustion.

## H5 confirmatory (N-A, N-C, N-D, N-F)

| Parameter | Value |
| --- | ---: |
| model | logistic |
| elo0 / elo1 | 0 / 10 |
| alpha / beta | 0.00625 / 0.05 |
| Level / Temperature | 1 / 0 |
| rounds / games | 20 000 / 40 000 |
| order | sequential on seeded shuffle |
| truncation fallback | 98.75% CI |
| expected games band | ~8–40k |
| decision | H5 only (exploratory cannot override) |

Fill and commit `tools/benchmark/harness/h5_build.json` before games.

## Structural gate (S2)

Telemetry (`Telemetry=true`):

```text
info string nabla_telemetry level=… param_hash=… evaluations=… nodes=… seldepth=… budget_exhausted=0|1
```

Fail on: binary SHA mismatch; non-`Param_*` option drift; wrong Level;
`param_hash` outside the allowed set; seldepth > L0:2 / L1–L2:`Q_HARD_PLY`=32;
any `budget_exhausted`; L2→L1 low-time fallback on the primary track.

## Anchors / controls

Declared in `harness/config.py`: Stockfish depth 1–3 and nodes 64…4096;
AB-PeSTO depth 0–2; Maia-1100/1500/1900 at 1 node (SHA256 in `hashes.lock.json`).

## Artifacts / PGN policy

- Under `benchmarks/harness/artifacts/` (gitignored).
- Do **not** commit any file > 5 MB; harness culls after zstd.
- Lockfile: `tools/benchmark/hashes.lock.json`.

## Layout

```text
tools/benchmark/
  HARNESS.md
  run_harness.py
  provision_linux.py
  hashes.lock.json
  harness/
    gsprt.py
    structural.py
    registration.py
    h5_build.json
    book.py
    sigma_pg.py
    config.py
    match.py
  tests/
    test_gsprt.py
docs/research/harness-registration.md
docs/research/harness-investigations.md
```
