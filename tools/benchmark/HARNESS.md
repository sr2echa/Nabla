# Nabla benchmark judging harness (v1, A1-rev1)

See [`docs/research/harness-registration.md`](../../docs/research/harness-registration.md).

## Commands

| Experiment | Command |
| --- | --- |
| Unit tests | `python3 tools/benchmark/run_harness.py test-gsprt` |
| Registration | `python3 tools/benchmark/run_harness.py show-registration` |
| Shuffle books | `python3 tools/benchmark/run_harness.py shuffle-book --book all` (lock: `harness/book_shuffle.lock.json`; verifies expected SHA256; `.shuf` gitignored) |
| FEN disjoint check | `python3 tools/benchmark/run_harness.py check-book-disjoint` |
| Determinism | `python3 tools/benchmark/run_harness.py validate-determinism` |
| A-vs-A′ | `python3 tools/benchmark/run_harness.py validate-ava-prime --perturb-milli 0` |
| σ_pg (PL-triggered) | `python3 tools/benchmark/run_harness.py measure-sigma-pg --level 1` |
| H5 | `python3 tools/benchmark/run_harness.py run-h5` |

## Primary (confirmatory + sigma)

```text
nodes=1000000000
```

No `tc=`. Post-run: any time forfeit or L2→L1 demotion ⇒ invalid run.
Clock-only L2@10+0.1 = **27 160** nodes.
