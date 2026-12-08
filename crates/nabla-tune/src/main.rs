//! Stage-A Texel tuner for Nabla energy coefficients.
//!
//! Fits the declared candidate set with a frozen logistic scale `k`, Hessian
//! gauge-fixing, Adam + central finite differences, and a Gaussian prior
//! whose strength `rho` is chosen on validation. Prints a Rust diff for
//! `Params::default` and writes `tune/out/params.json`; never edits `params.rs`.

mod dataset;
mod hessian;
mod knobs;
mod loss;

use std::collections::BTreeMap;
use std::env;
use std::fs;
use std::path::{Path, PathBuf};
use std::process;

use nabla_core::{Params, evaluate};
use serde_json::json;

use crate::dataset::{load_epd, materialize_dataset};
use crate::hessian::gauge_fix;
use crate::knobs::CANDIDATE;
use crate::loss::{
    EVAL_L1, Sample, central_grad, fit_scale, mse, mse_with_prior, project,
};

const DEFAULT_SEED: u64 = 20261208;
const MAX_ITERS: usize = 300;
const PATIENCE: usize = 20;
const HESSIAN_SUBSAMPLE: usize = 100_000;
const GRAD_SUBSAMPLE: usize = 100_000;
const RHO_SCREEN_ITERS: usize = 40;
const FD_FRAC: f32 = 1e-3;
const ADAM_LR: f32 = 5e-3;
const ADAM_B1: f32 = 0.9;
const ADAM_B2: f32 = 0.999;
const ADAM_EPS: f32 = 1e-8;
const EIG_TOL: f64 = 1e-6;
const RHO_GRID: &[f32] = &[0.0, 1e-4, 1e-3, 1e-2];

fn main() {
    let mut epd: Option<String> = None;
    let mut train_path: Option<String> = None;
    let mut val_path: Option<String> = None;
    let mut test_path: Option<String> = None;
    let mut out_dir = PathBuf::from("tune/out");
    let mut seed = DEFAULT_SEED;
    let mut materialize = false;
    let mut candidates: Option<PathBuf> = None;
    let mut target_quiet: usize = 1_000_000;
    let mut verify_twice = false;
    let mut max_iters = MAX_ITERS;

    let mut args = env::args().skip(1);
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--epd" => epd = Some(need(&mut args, "--epd")),
            "--train" => train_path = Some(need(&mut args, "--train")),
            "--val" => val_path = Some(need(&mut args, "--val")),
            "--test" => test_path = Some(need(&mut args, "--test")),
            "--out-dir" => out_dir = PathBuf::from(need(&mut args, "--out-dir")),
            "--seed" => {
                seed = need(&mut args, "--seed")
                    .parse()
                    .unwrap_or_else(|_| usage("--seed requires u64"));
            }
            "--materialize-dataset" => materialize = true,
            "--candidates" => candidates = Some(PathBuf::from(need(&mut args, "--candidates"))),
            "--target-quiet" => {
                target_quiet = need(&mut args, "--target-quiet")
                    .parse()
                    .unwrap_or_else(|_| usage("--target-quiet requires usize"));
            }
            "--sample-size" => {
                let _ = need(&mut args, "--sample-size"); // accepted for make_dataset.py compat
            }
            "--verify-twice" => verify_twice = true,
            "--max-iters" => {
                max_iters = need(&mut args, "--max-iters")
                    .parse()
                    .unwrap_or_else(|_| usage("--max-iters requires usize"));
            }
            "--help" | "-h" => {
                println!(
                    "Usage:\n  nabla-tune --train T --val V [--test T] [--out-dir DIR]\n  nabla-tune --epd SAMPLE [--verify-twice]\n  nabla-tune --materialize-dataset --candidates C --out-dir DIR"
                );
                return;
            }
            other => usage(&format!("unknown argument: {other}")),
        }
    }

    if materialize {
        let c = candidates.unwrap_or_else(|| usage("--materialize-dataset needs --candidates"));
        // When materializing, --out-dir is the data directory (default tune/data).
        let dest = if out_dir == PathBuf::from("tune/out") {
            PathBuf::from("tune/data")
        } else {
            out_dir
        };
        let man = materialize_dataset(&c, &dest, seed, target_quiet);
        println!("{}", serde_json::to_string_pretty(&man).unwrap());
        return;
    }

    let (train, val, test) = if let (Some(tr), Some(va)) = (train_path, val_path) {
        let train = load_epd(&tr);
        let val = load_epd(&va);
        let test = test_path.map(|p| load_epd(&p)).unwrap_or_default();
        (train, val, test)
    } else if let Some(path) = epd {
        let all = load_epd(&path);
        let mut train = Vec::new();
        let mut val = Vec::new();
        for (i, s) in all.into_iter().enumerate() {
            if i % 10 == 9 {
                val.push(s);
            } else {
                train.push(s);
            }
        }
        (train, val, Vec::new())
    } else {
        usage("provide --train/--val or --epd");
    };

    if train.len() < 100 || val.is_empty() {
        eprintln!(
            "need ≥100 train and non-empty val (got {} / {})",
            train.len(),
            val.len()
        );
        process::exit(1);
    }

    println!(
        "loaded train={} val={} test={}",
        train.len(),
        val.len(),
        test.len()
    );

    let defaults = Params::default();
    let k = fit_scale(&train, &defaults);
    println!("fitted logistic scale k = {k:.8} (frozen)");

    // Hessian subsample (fixed prefix of train for determinism).
    let hess_n = HESSIAN_SUBSAMPLE.min(train.len());
    let hess_samples = &train[..hess_n];
    println!("Hessian on fixed train subsample n={hess_n}");
    let gauge = gauge_fix(hess_samples, &defaults, k, CANDIDATE, FD_FRAC, EIG_TOL);
    println!("condition number before freeze: {:.6e}", gauge.cond_before);
    println!("condition number after freeze:  {:.6e}", gauge.cond_after);
    println!("frozen by Hessian ({}): {:?}", gauge.frozen.len(), gauge.frozen);
    println!("eigenvalues (ascending, all {}):", gauge.eigenvalues.len());
    for (i, e) in gauge.eigenvalues.iter().enumerate() {
        println!("  λ[{i:02}] = {e:.8e}");
    }
    println!("top components of smallest 5 eigenvectors:");
    for (i, tops) in gauge.smallest5_top.iter().enumerate() {
        let comps: Vec<String> = tops
            .iter()
            .map(|(n, v)| format!("{n}:{v:.4}"))
            .collect();
        println!("  evec#{i}: {}", comps.join(", "));
    }

    let active: Vec<&str> = gauge.active.clone();
    println!("active parameters: {}", active.len());

    let grad_n = GRAD_SUBSAMPLE.min(train.len());
    let grad_samples = &train[..grad_n];
    println!("Adam gradients on fixed train subsample n={grad_n}");

    let train_before = mse(&train, &defaults, k);
    let val_before = mse(&val, &defaults, k);
    let test_before = if test.is_empty() {
        f32::NAN
    } else {
        mse(&test, &defaults, k)
    };
    println!(
        "MSE before: train={train_before:.8} val={val_before:.8} test={test_before:.8}"
    );

    // Screen rho on validation with a short Adam run, then refit the winner.
    let mut best_rho = 0.0f32;
    let mut best_screen = f32::INFINITY;
    for &rho in RHO_GRID {
        println!("=== rho screen rho={rho} (max {RHO_SCREEN_ITERS} iters) ===");
        let (_fitted, _trace, val_mse) = adam_fit(
            &train,
            &val,
            grad_samples,
            &defaults,
            k,
            &active,
            rho,
            RHO_SCREEN_ITERS.min(max_iters),
        );
        println!("rho={rho}: screen val MSE={val_mse:.8}");
        if val_mse < best_screen {
            best_screen = val_mse;
            best_rho = rho;
        }
    }
    println!("chosen rho={best_rho} (screen val MSE={best_screen:.8}); refitting");
    let (best_params, best_trace, best_val) = adam_fit(
        &train,
        &val,
        grad_samples,
        &defaults,
        k,
        &active,
        best_rho,
        max_iters,
    );
    println!("refit rho={best_rho}: best val MSE={best_val:.8}");

    let train_after = mse(&train, &best_params, k);
    let val_after = mse(&val, &best_params, k);
    let test_after = if test.is_empty() {
        f32::NAN
    } else {
        mse(&test, &best_params, k)
    };
    println!(
        "MSE after:  train={train_after:.8} val={val_after:.8} test={test_after:.8}"
    );

    // Val MSE with chi forced to 0.
    let mut chi0 = best_params.clone();
    chi0.set("chi", 0.0);
    let val_chi0 = mse(&val, &chi0, k);
    println!("val MSE at optimum with chi forced to 0: {val_chi0:.8}");

    // Per-term contribution std on val (before/after).
    let term_std_before = term_stds(&val, &defaults);
    let term_std_after = term_stds(&val, &best_params);
    println!("per-term |contribution| std on val (before -> after):");
    for name in [
        "mat", "flux", "terr", "ex", "king", "trop", "pawn", "conf", "tempo",
    ] {
        let b = term_std_before[name];
        let a = term_std_after[name];
        let flag = if (name == "terr" || name == "king") && b > 1e-9 && a < 0.5 * b {
            "  ** DROP>50%"
        } else {
            ""
        };
        println!("  {name:<6} {b:.6} -> {a:.6}{flag}");
    }

    print_rust_diff(&defaults, &best_params, &active, &gauge.frozen);
    write_outputs(
        &out_dir,
        &defaults,
        &best_params,
        &active,
        &gauge,
        k,
        best_rho,
        train_before,
        val_before,
        test_before,
        train_after,
        val_after,
        test_after,
        val_chi0,
        &term_std_before,
        &term_std_after,
        &best_trace,
    );

    if verify_twice {
        let m1 = mse(&train, &best_params, k);
        let m2 = mse(&train, &best_params, k);
        assert_eq!(m1.to_bits(), m2.to_bits(), "MSE not bit-identical across reruns");
        let g1 = central_grad(grad_samples, &defaults, k, &defaults, 0.0, &active, FD_FRAC);
        let g2 = central_grad(grad_samples, &defaults, k, &defaults, 0.0, &active, FD_FRAC);
        assert_eq!(g1.len(), g2.len());
        for (a, b) in g1.iter().zip(g2.iter()) {
            assert_eq!(a.to_bits(), b.to_bits(), "gradient not bit-identical");
        }
        println!("verify-twice: bit-identical MSE and gradient OK");
    }
}

fn adam_fit(
    train: &[Sample],
    val: &[Sample],
    grad_samples: &[Sample],
    defaults: &Params,
    k: f32,
    active: &[&str],
    rho: f32,
    max_iters: usize,
) -> (Params, Vec<ValueLite>, f32) {
    let mut params = defaults.clone();
    project(&mut params, active);
    let mut m = vec![0.0f32; active.len()];
    let mut v = vec![0.0f32; active.len()];
    let mut best = params.clone();
    let mut best_val = mse_with_prior(val, &params, k, defaults, 0.0); // early-stop on data MSE
    let mut stale = 0usize;
    let mut trace = Vec::new();

    for t in 1..=max_iters {
        let g = central_grad(grad_samples, &params, k, defaults, rho, active, FD_FRAC);
        let bc1 = 1.0 - libm::powf(ADAM_B1, t as f32);
        let bc2 = 1.0 - libm::powf(ADAM_B2, t as f32);
        for i in 0..active.len() {
            m[i] = ADAM_B1 * m[i] + (1.0 - ADAM_B1) * g[i];
            v[i] = ADAM_B2 * v[i] + (1.0 - ADAM_B2) * g[i] * g[i];
            let mhat = m[i] / bc1;
            let vhat = v[i] / bc2;
            let width = knobs::range_width(active[i]);
            let step = ADAM_LR * width * mhat / (vhat.sqrt() + ADAM_EPS);
            let cur = params.get(active[i]).unwrap_or(0.0);
            params.set(active[i], cur - step);
        }
        project(&mut params, active);

        let tr = mse(train, &params, k);
        let va = mse(val, &params, k);
        trace.push(ValueLite {
            iter: t,
            train_mse: tr,
            val_mse: va,
        });
        if t % 10 == 0 || t == 1 {
            println!("  iter {t:3}: train={tr:.8} val={va:.8}");
        }
        if va + 1e-12 < best_val {
            best_val = va;
            best = params.clone();
            stale = 0;
        } else {
            stale += 1;
            if stale >= PATIENCE {
                println!("  early stop at iter {t} (patience {PATIENCE})");
                break;
            }
        }
    }
    (best, trace, best_val)
}

struct ValueLite {
    iter: usize,
    train_mse: f32,
    val_mse: f32,
}

fn term_stds(samples: &[Sample], params: &Params) -> BTreeMap<&'static str, f32> {
    let mut acc = BTreeMap::new();
    let names = [
        "mat", "flux", "terr", "ex", "king", "trop", "pawn", "conf", "tempo",
    ];
    let mut sums = [0.0f64; 9];
    let mut sumsq = [0.0f64; 9];
    let n = samples.len() as f64;
    for s in samples {
        let t = evaluate(&s.pos, params, &EVAL_L1);
        let vals = [
            t.mat, t.flux, t.terr, t.ex, t.king, t.trop, t.pawn, t.conf, t.tempo,
        ];
        for i in 0..9 {
            let x = f64::from(vals[i]);
            sums[i] += x;
            sumsq[i] += x * x;
        }
    }
    for (i, name) in names.iter().enumerate() {
        let mean = sums[i] / n;
        let var = (sumsq[i] / n - mean * mean).max(0.0);
        acc.insert(*name, var.sqrt() as f32);
    }
    acc
}

fn print_rust_diff(old: &Params, new: &Params, active: &[&str], frozen: &[String]) {
    println!("// --- Rust diff for Params::default (tuned only; not auto-applied) ---");
    let mut all: Vec<&str> = active.to_vec();
    for f in frozen {
        // show frozen-by-hessian unchanged
        let _ = f;
    }
    all.sort();
    for name in CANDIDATE {
        let a = old.get(name).unwrap_or(0.0);
        let b = new.get(name).unwrap_or(0.0);
        if (a - b).abs() > 1e-8 {
            let (lo, hi) = Params::range(name).unwrap();
            let mut flags = Vec::new();
            if (b - lo).abs() < 1e-6 || (b - hi).abs() < 1e-6 {
                flags.push("RANGE_BOUND");
            }
            if let Some(floor) = knobs::hard_floor(name) {
                if (b - floor).abs() < 1e-6 {
                    flags.push("FLOOR");
                }
            }
            let flag = if flags.is_empty() {
                String::new()
            } else {
                format!("  // {}", flags.join(","))
            };
            println!("// {name}: {a} -> {b}{flag}");
            println!("{name} = {b}, [{lo}, {hi}],");
        }
    }
    println!("// --- end diff ---");
}

fn write_outputs(
    out_dir: &Path,
    old: &Params,
    new: &Params,
    active: &[&str],
    gauge: &hessian::GaugeResult,
    k: f32,
    rho: f32,
    train_before: f32,
    val_before: f32,
    test_before: f32,
    train_after: f32,
    val_after: f32,
    test_after: f32,
    val_chi0: f32,
    term_before: &BTreeMap<&str, f32>,
    term_after: &BTreeMap<&str, f32>,
    trace: &[ValueLite],
) {
    fs::create_dir_all(out_dir).expect("out dir");
    let mut tuned = BTreeMap::new();
    for name in Params::NAMES {
        let ov = old.get(name).unwrap_or(0.0);
        let nv = new.get(name).unwrap_or(0.0);
        let status = if knobs::ALWAYS_FROZEN.contains(name) {
            "always_frozen"
        } else if gauge.frozen.iter().any(|f| f == name) {
            "hessian_frozen"
        } else if active.contains(name) {
            "tuned"
        } else if CANDIDATE.contains(name) {
            "candidate"
        } else {
            "other"
        };
        tuned.insert(
            name.to_string(),
            json!({
                "old": ov,
                "new": nv,
                "status": status,
            }),
        );
    }
    let report = json!({
        "k": k,
        "rho": rho,
        "hessian_subsample": HESSIAN_SUBSAMPLE,
        "grad_subsample": GRAD_SUBSAMPLE,
        "active": active,
        "frozen_hessian": gauge.frozen,
        "eigenvalues": gauge.eigenvalues,
        "cond_before": gauge.cond_before,
        "cond_after": gauge.cond_after,
        "mse": {
            "train_before": train_before,
            "val_before": val_before,
            "test_before": test_before,
            "train_after": train_after,
            "val_after": val_after,
            "test_after": test_after,
            "val_chi0": val_chi0,
        },
        "term_std_val": {
            "before": term_before,
            "after": term_after,
        },
        "params": tuned,
        "param_hash_old": old.hash_hex(),
        "param_hash_new": new.hash_hex(),
        "trace": trace.iter().map(|t| json!({
            "iter": t.iter,
            "train_mse": t.train_mse,
            "val_mse": t.val_mse,
        })).collect::<Vec<_>>(),
    });
    let path = out_dir.join("params.json");
    fs::write(&path, serde_json::to_string_pretty(&report).unwrap() + "\n").expect("write params");
    println!("wrote {}", path.display());
}

fn need(args: &mut impl Iterator<Item = String>, flag: &str) -> String {
    args.next()
        .unwrap_or_else(|| usage(&format!("{flag} requires a value")))
}

fn usage(msg: &str) -> ! {
    eprintln!("error: {msg}");
    process::exit(2);
}
