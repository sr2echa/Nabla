# Stage A fan-out jobs (plan v2.3 / pin23)

Prerequisite: fetch dataset from `tune/texel-v1-data` and decompress; build `nabla-tune`.

```sh
git fetch origin tune/texel-v1-data
git checkout origin/tune/texel-v1-data -- tune/data
zstd -d -f tune/data/*.epd.zst
cargo build -p nabla-tune --release
BIN=./target/release/nabla-tune
INIT=tune/configs/v0_1_params.json
TR="--train tune/data/train.epd --val tune/data/val.epd"
```

**Freezes.** Produce them with `hessian` (must record `gauge_rule: "v2.2"`). Do **not** use
`tune/freezes_v0_1.json` — `fit --freezes` rejects any freezes JSON lacking `gauge_rule == "v2.2"`.

**Sampling.** Gradients and the default Hessian use the same seeded 100k sample
(`--grad-seed 20261208`, algorithm `splitmix64-pfy-v1`). Pass `--hessian-sample prefix`
only to reproduce the historical prefix Hessian bit-for-bit against `tune/freezes_v0_1.json`.

## Jobs

```sh
# Hessian at v0.1 (seeded; expect frozen == [])
$BIN hessian --at $INIT $TR --hessian-sample seeded --hessian-subsample 100000 \
  --dump-hessian tune/out/hh_v0_1.json --out tune/out/freezes_v0_1_v22.json
FREEZES=tune/out/freezes_v0_1_v22.json

# Optional math check: prefix sample must match tune/freezes_v0_1.json eigenvalues
$BIN hessian --at $INIT $TR --hessian-sample prefix --hessian-subsample 100000 \
  --out tune/out/hessian_prefix_check.json

# ρ screen (200k pool prefix; seeded grad subsample)
$BIN fit --init $INIT --freezes $FREEZES $TR --rho 1e-4 --subsample 200000 \
  --grad-subsample 100000 --grad-seed 20261208 --max-iters 40 --out tune/out/rho_screen_1e-4.json
$BIN fit --init $INIT --freezes $FREEZES $TR --rho 1e-3 --subsample 200000 \
  --grad-subsample 100000 --grad-seed 20261208 --max-iters 40 --out tune/out/rho_screen_1e-3.json

# shipped fit 1 (chosen ρ; default pick 1e-4 if screen agrees)
$BIN fit --init $INIT --freezes $FREEZES $TR --rho 1e-4 --subsample full \
  --grad-subsample 100000 --grad-seed 20261208 --max-iters 300 --out tune/out/fit1.json

# fit 2 diagnostic: ρ=0, no floors, warm-start from v0.1 (O2) — never from fit1.json
$BIN fit --init $INIT --freezes $FREEZES $TR --rho 0 --no-floors --polish \
  --subsample full --grad-subsample 100000 --grad-seed 20261208 --max-iters 100 \
  --out tune/out/fit2.json

# χ=0 refit (warm-start from fit1)
$BIN fit --init tune/out/fit1.json --freezes $FREEZES $TR --rho 1e-4 --fix chi=0 \
  --subsample full --grad-subsample 100000 --grad-seed 20261208 --max-iters 100 \
  --out tune/out/fit_chi0.json

# M4 gradcheck (both coordinate systems). Failing either system → run polish.
$BIN gradcheck --at tune/out/fit1.json $TR --rho 1e-4 --grad-seed 20261208 \
  --grad-subsample 100000 --hessian-dump tune/out/hh_opt.json --out tune/out/gradcheck_fit1.json

# Full-N polish (also embedded via fit --polish; fit 2 always polishes)
$BIN polish --init tune/out/fit1.json $TR --rho 1e-4 --freezes $FREEZES \
  --out tune/out/params_polished.json

# After polish: re-run hessian --dump-hessian, gradcheck, readouts
$BIN hessian --at tune/out/params_polished.json $TR --hessian-sample seeded \
  --dump-hessian tune/out/hh_polished.json --out tune/out/hessian_polished.json
$BIN readouts --models v0_1=$INIT,fit1=tune/out/fit1.json,fit2=tune/out/fit2.json \
  $TR --decision-suite tune/data/suite_1k.epd --out tune/out/readouts.json

# Confirmatory test MSE only (the sole subcommand allowed to read --test)
$BIN final-report --at tune/out/fit1.json --test tune/data/test.epd --out tune/out/final_report.json
```

## Readouts

```sh
python3 tune/scripts/gauge_v22.py --dump-hessian tune/out/hh_v0_1.json \
  --at $INIT --freezes tune/out/freezes_v0_1_v22.json
python3 tools/tune/row_order_report.py --train tune/data/train.epd
```
