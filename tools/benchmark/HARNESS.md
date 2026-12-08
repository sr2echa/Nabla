# Nabla benchmark judging harness (v1)

Pentanomial GSPRT match runner, search-envelope gate, Linux provisioning, and
anchor/control configs. Does **not** replace `run_suite.py`; it is the
judging layer for A/B tests (protocol SPRT) and reproducibility.

## One command per experiment

| Experiment | Command |
| --- | --- |
| Provision pinned tools | `python3 tools/benchmark/provision_linux.py` |
| GSPRT unit tests | `python3 tools/benchmark/run_harness.py test-gsprt` |
| Telemetry bit-identity | `python3 tools/benchmark/run_harness.py verify-telemetry` |
| Show anchors/controls | `python3 tools/benchmark/run_harness.py show-config` |
| Calibrate envelopes | `python3 tools/benchmark/run_harness.py calibrate-envelope --mode clock --games 40` |
| A-vs-A (L0/L1/L2 × clock+nodes) | `python3 tools/benchmark/run_harness.py a-vs-a --levels 0,1,2 --modes clock,nodes` |
| Ordo / SF-count notes | `python3 tools/benchmark/run_harness.py investigate` |

Seeds: `BASE_SEED = 20261208` (`harness/config.py`). Every run JSON records
`seed`, `book`, `threads=1`, `hash_mb=16`, and `adjudication=none`.

## GSPRT defaults

| Parameter | Default |
| --- | ---: |
| `elo0` | 0 |
| `elo1` | 5 |
| `alpha` | 0.05 |
| `beta` | 0.05 |
| model | normalized (fishtest GSPRT / pentanomial) |
| pairing | colour-reversed (`-repeat`) from `8moves_v3.pgn`, `order=random`, sampled ≤ book size |
| cap | SPRT stop or 4 000 games |
| TC (clock mode) | `2+0.02` |
| Fixed-node twin | L0: 64 · L1: 512 · L2: 4096 nodes/move |

LLR and bounds are logged per match under
`benchmarks/harness/artifacts/<tag>/<tag>.llr.jsonl`.

## Search-envelope gate

Telemetry UCI option (`Telemetry=true`) emits after each decision:

```text
info string nabla_telemetry level=… param_hash=… evaluations=… nodes=… seldepth=…
```

Read-only; verified bit-identical bestmoves with Telemetry on/off on the 16
bench FENs.

**Tolerances (strict):**

| Metric | Tolerance | Rationale |
| --- | --- | --- |
| `max_ply` (seldepth) | **+0** absolute | Level mix-ups change ply immediately |
| `mean_nodes` | **+1.5%** relative | Same-run A-vs-B opening mix is matched; measured \|mean_A−mean_B\|/mean on L0 nodes A-vs-A was ≪1%; 1.5% ≈ 2× a conservative bound. Cross-run baselines (short cal vs long SPRT) can shift ~5% from position-mix alone — prefer same-run A/B. |
| `p95_nodes` | **+1.5%** relative | Same |
| `Level` / `param_hash` | exact match | Wrong binary / wrong Level is a hard fail |

Primary gate mode for A-vs-A: **same-run A-vs-B** (engine A moves → baseline, engine B → candidate). Absolute envelopes from calibration still written to `benchmarks/harness/baselines/envelope_L{level}_{mode}.json` for documentation.

## Anchors / controls (config entries)

Declared in `harness/config.py` / `show-config`:

- Stockfish depth 1 / 2 / 3 (`Threads=1`, `Hash=16`)
- Stockfish nodes 64 / 256 / 1024 / 4096
- AB-PeSTO depth 0 / 1 / 2
- Maia-1100/1500/1900 at 1 node (net SHA256 in `hashes.lock.json`)

These replace wall-clock `UCI_Elo` anchors (invalid at short TC; see audit).

## Artifacts / PGN policy

- Raw + `.pgn.zst` under `benchmarks/harness/artifacts/` (gitignored).
- **Do not commit any file > 5 MB**; the harness deletes raw PGNs above that
  threshold after compression and reports sizes in the run JSON.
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
    envelope.py
    config.py
    match.py
  tests/
    test_gsprt.py
benchmarks/harness/          # run outputs (partially gitignored)
docs/research/harness-investigations.md
```
