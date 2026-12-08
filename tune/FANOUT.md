# Stage A fan-out jobs (plan v2.1)

Prerequisite: fetch dataset from `tune/texel-v1-data` and decompress; build `nabla-tune`.

```sh
git fetch origin tune/texel-v1-data
git checkout origin/tune/texel-v1-data -- tune/data
zstd -d -f tune/data/*.epd.zst
cargo build -p nabla-tune --release
BIN=./target/release/nabla-tune
INIT=tune/configs/v0_1_params.json
FREEZES=tune/freezes_v0_1.json
TR="--train tune/data/train.epd --val tune/data/val.epd"
```

## Jobs

```sh
# ρ screen (200k)
$BIN fit --init $INIT --freezes $FREEZES $TR --rho 1e-4 --subsample 200000 \
  --grad-subsample 100000 --max-iters 40 --out tune/out/rho_screen_1e-4.json
$BIN fit --init $INIT --freezes $FREEZES $TR --rho 1e-3 --subsample 200000 \
  --grad-subsample 100000 --max-iters 40 --out tune/out/rho_screen_1e-3.json

# shipped fit (use chosen ρ; default pick is 1e-4 if screen agrees)
$BIN fit --init $INIT --freezes $FREEZES $TR --rho 1e-4 --subsample full \
  --grad-subsample 100000 --max-iters 300 --out tune/out/fit1.json

# diagnostic (ρ=0, no floors, warm-start from fit1)
$BIN fit --init tune/out/fit1.json --freezes $FREEZES $TR --rho 0 --no-floors \
  --subsample full --grad-subsample 100000 --max-iters 100 --out tune/out/fit2.json

# χ=0 refit (warm-start from fit1)
$BIN fit --init tune/out/fit1.json --freezes $FREEZES $TR --rho 1e-4 --fix chi=0 \
  --subsample full --grad-subsample 100000 --max-iters 100 --out tune/out/fit_chi0.json

# Hessian at optimum
$BIN hessian --at tune/out/fit1.json $TR --subsample 100000 --out tune/out/hessian_opt.json

# k refit
$BIN krefit --init tune/out/fit1.json $TR --out tune/out/krefit.json

# collapse-guard readouts
$BIN readouts --models v0_1=$INIT,fit1=tune/out/fit1.json,fit2=tune/out/fit2.json \
  $TR --decision-suite tune/data/suite_1k.epd --out tune/out/readouts.json
```
