# SPRT round-cap evidence (fastchess 1.8.3 / d7b47e8)

Plumbing only. Openings outside every registered audit slice
(`noob.shuf` indices 49,501+). Not a measurement.

## Binary

- fastchess SHA256 `091bf93dcf08e15d14b77bc2374d0a423982b32200e8add69f17bace3a34b31f`
- `fastchess alpha 1.8.3 compiled for ubuntu-22.04 20261107-d7b47e8 (CI)`

## Command (summary)

Identical Nabla engines, `nodes=10000`, `-rounds 2 -games 2 -concurrency 1`,
SPRT `elo0=-1000 elo1=1000` (wide band so LLR stays mid-continue), openings
from `benchmarks/harness/scratch/smoke/sprt_cap.epd`.

## Cap-case result

At the round cap (4 games = 2 rounds × 2), fastchess printed **no**
`SPRT (…) completed - H0/H1 was accepted` line. Final lines were:

```text
Games: 4, Wins: 2, Losses: 2, Draws: 0, Points: 2.0 (50.00 %)
Ptnml(0-2): [0, 0, 2, 0, 0], WL/DD Ratio: inf
LLR: -nan (nan%) (-2.94, 2.94) [-1000.00, 1000.00]
--------------------------------------------------
Finished match
```

This matches the d7b47e8 control flow where `match_count_++` runs after
`updateSprtStatus`, so the `match_count_ == final_matchcount_` cap branch
does not fire on the last game. Harness rule (independent of that print):
**at the cap, verdict comes from the exact LLR vs the bounds; continue ⇒
INCONCLUSIVE, never accept.**

Full stdout: `sprt_cap.stdout.txt` (committed; &lt; 2 KB).
