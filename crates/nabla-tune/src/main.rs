//! Fan-out Stage-A jobs for Nabla Texel tuning (plan v2.1).
//!
//! Subcommands write a JSON result (including timing) and never edit
//! `params.rs`. Long multi-stage pipelines are split so cloud agents can
//! run each job from committed inputs.

use std::collections::BTreeMap;
use std::collections::hash_map::DefaultHasher;
use std::env;
use std::fs;
use std::hash::{Hash, Hasher};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process;

use nabla_core::{Params, evaluate};
use nabla_tune::adam;
use nabla_tune::dataset::{DEFAULT_SUITE_SIZE, load_epd, load_suite_epd, materialize_dataset};
use nabla_tune::grad;
use nabla_tune::hessian::gauge_fix;
use nabla_tune::loss::{EVAL_L1, Sample, fit_scale, mse, sqerrs_with_config};
use nabla_tune::params_io::{
    load_freezes, load_k, load_params, params_to_map, write_json, write_params_file,
};
use nabla_tune::table;
use nabla_tune::timing::Stopwatch;
use nabla_tune::triggers::{
    material_ordering_ok, print_trigger_table, round_params, run_collapse_guard,
};
use serde_json::json;

const DEFAULT_SEED: u64 = 20261208;
const DEFAULT_HESSIAN_N: usize = 100_000;
const DEFAULT_GRAD_N: usize = 100_000;
const GATE_N: usize = 10_000;

fn main() {
    let mut args: Vec<String> = env::args().skip(1).collect();
    if args.is_empty() || args.iter().any(|a| a == "-h" || a == "--help") {
        print_help();
        return;
    }
    let _ = table::load();

    let cmd = args.remove(0);
    match cmd.as_str() {
        "hessian" => cmd_hessian(&args),
        "fit" => cmd_fit(&args),
        "krefit" => cmd_krefit(&args),
        "readouts" => cmd_readouts(&args),
        "lossgrad" => cmd_lossgrad(&args),
        "dump-defaults" => cmd_dump_defaults(&args),
        "check-numerics" => cmd_check_numerics(&args),
        "materialize-dataset" => cmd_materialize(&args),
        "gradient-gate" => cmd_gradient_gate(&args),
        // Legacy flag-style entry points kept for existing scripts.
        "--check-numerics" => {
            args.insert(0, "--check-numerics".into());
            cmd_check_numerics(&args);
        }
        "--materialize-dataset" => {
            args.insert(0, "--materialize-dataset".into());
            cmd_materialize(&args);
        }
        other => usage(&format!(
            "unknown command '{other}'; expected hessian|fit|krefit|readouts|lossgrad|check-numerics|materialize-dataset"
        )),
    }
}

fn print_help() {
    println!(
        "\
Usage:
  nabla-tune hessian --at PARAMS.json --train T --val V [--subsample N] [--out PATH]
  nabla-tune fit --init PARAMS.json --train T --val V --rho R --subsample N|full \\
      [--freezes FREEZES.json] [--no-floors] [--fix chi=0] [--grad-subsample N] \\
      [--max-iters N] [--out PATH]
  nabla-tune krefit --init PARAMS.json --train T [--val V] [--out PATH]
  nabla-tune readouts --models v0_1=P0.json,fit1=P1.json,fit2=P2.json \\
      --train T --val V [--decision-suite S] [--freezes F] [--k K] [--out PATH]
  nabla-tune lossgrad --at PARAMS.json --train T [--out PATH]
  nabla-tune dump-defaults [--out PATH]
  nabla-tune gradient-gate --train T [--at PARAMS.json] [--out PATH]
  nabla-tune check-numerics --epd SAMPLE [--dump-path PATH]
  nabla-tune materialize-dataset --candidates C --out-dir DIR [...]

Each job writes a JSON result including timing {{wall_s, cpu_s, threads, nproc, us_per_eval}}."
    );
}

// --- shared flag parsing ----------------------------------------------------

#[derive(Default)]
struct CommonPaths {
    train: Option<PathBuf>,
    val: Option<PathBuf>,
    test: Option<PathBuf>,
    out: Option<PathBuf>,
    at: Option<PathBuf>,
    init: Option<PathBuf>,
    freezes: Option<PathBuf>,
    decision_suite: Option<PathBuf>,
    epd: Option<PathBuf>,
    dump_path: Option<PathBuf>,
    candidates: Option<PathBuf>,
    out_dir: Option<PathBuf>,
    exclusions: Option<PathBuf>,
    suite_pool: Option<PathBuf>,
}

struct JobFlags {
    paths: CommonPaths,
    rho: Option<f64>,
    subsample: Option<String>,
    grad_subsample: usize,
    hessian_subsample: usize,
    max_iters: usize,
    no_floors: bool,
    fix: BTreeMap<String, f64>,
    models: Option<String>,
    k_override: Option<f64>,
    seed: u64,
    target_quiet: usize,
    suite_size: usize,
}

fn parse_flags(args: &[String]) -> JobFlags {
    let mut f = JobFlags {
        paths: CommonPaths::default(),
        rho: None,
        subsample: None,
        grad_subsample: DEFAULT_GRAD_N,
        hessian_subsample: DEFAULT_HESSIAN_N,
        max_iters: adam::MAX_ITERS,
        no_floors: false,
        fix: BTreeMap::new(),
        models: None,
        k_override: None,
        seed: DEFAULT_SEED,
        target_quiet: 1_000_000,
        suite_size: DEFAULT_SUITE_SIZE,
    };
    let mut it = args.iter().cloned().peekable();
    while let Some(arg) = it.next() {
        let next = |it: &mut std::iter::Peekable<_>, flag: &str| -> String {
            it.next()
                .unwrap_or_else(|| usage(&format!("{flag} requires a value")))
        };
        match arg.as_str() {
            "--train" => f.paths.train = Some(PathBuf::from(next(&mut it, "--train"))),
            "--val" => f.paths.val = Some(PathBuf::from(next(&mut it, "--val"))),
            "--test" => f.paths.test = Some(PathBuf::from(next(&mut it, "--test"))),
            "--out" => f.paths.out = Some(PathBuf::from(next(&mut it, "--out"))),
            "--at" => f.paths.at = Some(PathBuf::from(next(&mut it, "--at"))),
            "--init" => f.paths.init = Some(PathBuf::from(next(&mut it, "--init"))),
            "--freezes" => f.paths.freezes = Some(PathBuf::from(next(&mut it, "--freezes"))),
            "--decision-suite" => {
                f.paths.decision_suite = Some(PathBuf::from(next(&mut it, "--decision-suite")))
            }
            "--epd" => f.paths.epd = Some(PathBuf::from(next(&mut it, "--epd"))),
            "--dump-path" => f.paths.dump_path = Some(PathBuf::from(next(&mut it, "--dump-path"))),
            "--candidates" => {
                f.paths.candidates = Some(PathBuf::from(next(&mut it, "--candidates")))
            }
            "--out-dir" => f.paths.out_dir = Some(PathBuf::from(next(&mut it, "--out-dir"))),
            "--exclusions" => {
                f.paths.exclusions = Some(PathBuf::from(next(&mut it, "--exclusions")))
            }
            "--suite-pool" => {
                f.paths.suite_pool = Some(PathBuf::from(next(&mut it, "--suite-pool")))
            }
            "--rho" => {
                f.rho = Some(
                    next(&mut it, "--rho")
                        .parse()
                        .unwrap_or_else(|_| usage("--rho requires f64")),
                )
            }
            "--subsample" => f.subsample = Some(next(&mut it, "--subsample")),
            "--grad-subsample" => {
                f.grad_subsample = next(&mut it, "--grad-subsample")
                    .parse()
                    .unwrap_or_else(|_| usage("--grad-subsample requires usize"))
            }
            "--hessian-subsample" | "--subsample-hess" => {
                // alias: plain --subsample on hessian sets this too
                f.hessian_subsample = next(&mut it, "--hessian-subsample")
                    .parse()
                    .unwrap_or_else(|_| usage("--hessian-subsample requires usize"))
            }
            "--max-iters" => {
                f.max_iters = next(&mut it, "--max-iters")
                    .parse()
                    .unwrap_or_else(|_| usage("--max-iters requires usize"))
            }
            "--no-floors" => f.no_floors = true,
            "--fix" => {
                let spec = next(&mut it, "--fix");
                let (name, val) = spec
                    .split_once('=')
                    .unwrap_or_else(|| usage("--fix expects name=value"));
                let v: f64 = val
                    .parse()
                    .unwrap_or_else(|_| usage("--fix value must be f64"));
                f.fix.insert(name.to_string(), v);
            }
            "--models" => f.models = Some(next(&mut it, "--models")),
            "--k" => {
                f.k_override = Some(
                    next(&mut it, "--k")
                        .parse()
                        .unwrap_or_else(|_| usage("--k requires f64")),
                )
            }
            "--seed" => {
                f.seed = next(&mut it, "--seed")
                    .parse()
                    .unwrap_or_else(|_| usage("--seed requires u64"))
            }
            "--target-quiet" => {
                f.target_quiet = next(&mut it, "--target-quiet")
                    .parse()
                    .unwrap_or_else(|_| usage("--target-quiet requires usize"))
            }
            "--suite-size" => {
                f.suite_size = next(&mut it, "--suite-size")
                    .parse()
                    .unwrap_or_else(|_| usage("--suite-size requires usize"))
            }
            "--check-numerics" | "--materialize-dataset" => {}
            other => usage(&format!("unknown flag: {other}")),
        }
    }
    f
}

fn load_train_val(f: &JobFlags) -> (Vec<Sample>, Vec<Sample>, Vec<Sample>) {
    let train = load_epd(
        f.paths
            .train
            .as_ref()
            .unwrap_or_else(|| usage("--train is required"))
            .to_str()
            .unwrap(),
    );
    let val = match &f.paths.val {
        Some(p) => load_epd(p.to_str().unwrap()),
        None => Vec::new(),
    };
    let test = match &f.paths.test {
        Some(p) => load_epd(p.to_str().unwrap()),
        None => Vec::new(),
    };
    (train, val, test)
}

fn parse_subsample(spec: &Option<String>, n: usize, default_n: usize) -> usize {
    match spec.as_deref() {
        None => default_n.min(n),
        Some("full") => n,
        Some(s) => s
            .parse::<usize>()
            .unwrap_or_else(|_| usage("--subsample requires N|full"))
            .min(n),
    }
}

fn resolve_active(freezes_path: Option<&Path>, fix: &BTreeMap<String, f64>) -> Vec<&'static str> {
    let mut active: Vec<&'static str> = if let Some(path) = freezes_path {
        load_freezes(path).active
    } else {
        table::tuned().to_vec()
    };
    for name in fix.keys() {
        active.retain(|a| a != &name.as_str());
    }
    active
}

fn apply_fixes(params: &mut Params, fix: &BTreeMap<String, f64>) {
    for (name, v) in fix {
        if !params.set(name, *v as f32) {
            usage(&format!("unknown --fix name: {name}"));
        }
    }
}

fn analytic_for(active: &[&str]) -> Vec<&'static str> {
    table::analytic()
        .iter()
        .copied()
        .filter(|n| active.contains(n))
        .collect()
}

// --- hessian ----------------------------------------------------------------

fn cmd_hessian(args: &[String]) {
    let f = parse_flags(args);
    let at = f
        .paths
        .at
        .clone()
        .unwrap_or_else(|| usage("hessian requires --at <params.json>"));
    let out = f
        .paths
        .out
        .clone()
        .unwrap_or_else(|| PathBuf::from("tune/freezes_v0_1.json"));
    let (train, _val, _) = load_train_val(&f);
    let params = load_params(&at);
    let k = f
        .k_override
        .or_else(|| load_k(&at))
        .unwrap_or_else(|| fit_scale(&train, &params));
    let n = parse_subsample(&f.subsample, train.len(), f.hessian_subsample);
    let candidates = table::tuned();

    println!(
        "hessian @ {} hash={} k={k:.8} n={n} (train={})",
        at.display(),
        params.hash_hex(),
        train.len()
    );
    let sw = Stopwatch::start();
    let gauge = gauge_fix(&train[..n], &params, k, &candidates);
    // Pair count ≈ n_diag*2 + n_off*4 for T-block, plus noise repeat, plus 50×50.
    let n_t = candidates.len();
    let pairs_t = n_t * (n_t - 1) / 2;
    let n_50 = n_t + table::theta_names().len();
    let pairs_50 = n_50 * (n_50 - 1) / 2;
    // coarse T + fine T (noise) + report 50
    let n_evals = ((n_t * 2 + pairs_t * 4) * 2 + (n_50 * 2 + pairs_50 * 4)) as u64 * n as u64;
    let timing = sw.elapsed();

    println!(
        "frozen ({}): {:?}  active={}",
        gauge.frozen.len(),
        gauge.frozen,
        gauge.active.len()
    );
    for (i, e) in gauge.eigenvalues.iter().enumerate() {
        println!("  λ[{i:02}] = {e:.8e}");
    }

    let report = json!({
        "job": "hessian",
        "at": at.display().to_string(),
        "param_hash": params.hash_hex(),
        "k": k,
        "subsample": n,
        "frozen": gauge.frozen,
        "active": gauge.active,
        "eigenvalues": gauge.eigenvalues,
        "negative_evals": gauge.negative_evals,
        "noise_floor": gauge.noise_floor,
        "cond_before": gauge.cond_before,
        "cond_after": gauge.cond_after,
        "smallest5_top": gauge.smallest5_top,
        "report_50_eigenvalues": gauge.report_50_eigenvalues,
        "values": params_to_map(&params),
        "timing": timing.to_json(n_evals),
    });
    write_json(&out, &report);
}

// --- fit --------------------------------------------------------------------

fn cmd_fit(args: &[String]) {
    let f = parse_flags(args);
    let init_path = f
        .paths
        .init
        .clone()
        .unwrap_or_else(|| usage("fit requires --init <params.json>"));
    let rho = f.rho.unwrap_or_else(|| usage("fit requires --rho"));
    let out = f.paths.out.clone().unwrap_or_else(|| {
        PathBuf::from(format!(
            "tune/out/fit_rho_{:.0e}{}.json",
            rho,
            if f.no_floors { "_nofloor" } else { "" }
        ))
    });
    let (train, val, _) = load_train_val(&f);
    if val.is_empty() {
        usage("fit requires --val");
    }
    let mut params = load_params(&init_path);
    apply_fixes(&mut params, &f.fix);
    let k = f
        .k_override
        .or_else(|| load_k(&init_path))
        .or_else(|| f.paths.freezes.as_ref().and_then(|p| load_freezes(p).k))
        .unwrap_or_else(|| fit_scale(&train, &params));

    let active = resolve_active(f.paths.freezes.as_deref(), &f.fix);
    let analytic = analytic_for(&active);
    let n_train = parse_subsample(&f.subsample, train.len(), train.len());
    let n_grad = f.grad_subsample.min(n_train);
    let train_fit = &train[..n_train];
    let grad_samples = &train_fit[..n_grad];
    let apply_floors = !f.no_floors;

    println!(
        "fit init={} hash={} k={k:.8} rho={rho} floors={apply_floors} active={} train_n={n_train} grad_n={n_grad} fix={:?}",
        init_path.display(),
        params.hash_hex(),
        active.len(),
        f.fix
    );

    let sw = Stopwatch::start();
    let result = adam::fit(
        train_fit,
        &val,
        grad_samples,
        &params,
        k,
        &active,
        &analytic,
        rho,
        f.max_iters,
        apply_floors,
    );
    // Rough eval count: per-iter train MSE + val MSE + 2*FD*grad_n for FD knobs + features pass.
    let n_fd = active.iter().filter(|n| !analytic.contains(n)).count();
    let iters = result.trace.len().max(1) as u64;
    let n_evals = iters
        * (n_train as u64 + val.len() as u64 + 2 * n_fd as u64 * n_grad as u64 + n_grad as u64);
    let timing = sw.elapsed();

    let train_mse = mse(train_fit, &result.params, k);
    let val_mse = mse(&val, &result.params, k);
    let report = json!({
        "job": "fit",
        "init": init_path.display().to_string(),
        "init_hash": params.hash_hex(),
        "rho": rho,
        "floors": apply_floors,
        "fix": f.fix,
        "active": active,
        "subsample": n_train,
        "grad_subsample": n_grad,
        "max_iters": f.max_iters,
        "iters_run": result.trace.len(),
        "best_val": result.best_val,
        "mse": { "train": train_mse, "val": val_mse },
        "k": k,
        "param_hash": result.params.hash_hex(),
        "values": params_to_map(&result.params),
        "trace": result.trace.iter().map(|t| json!({
            "iter": t.iter, "train_mse": t.train_mse, "val_mse": t.val_mse
        })).collect::<Vec<_>>(),
        "timing": timing.to_json(n_evals),
    });
    write_json(&out, &report);
}

// --- krefit -----------------------------------------------------------------

fn cmd_krefit(args: &[String]) {
    let f = parse_flags(args);
    let init_path = f
        .paths
        .init
        .clone()
        .unwrap_or_else(|| usage("krefit requires --init <params.json>"));
    let out = f
        .paths
        .out
        .clone()
        .unwrap_or_else(|| PathBuf::from("tune/out/krefit.json"));
    let (train, val, _) = load_train_val(&f);
    let params = load_params(&init_path);
    let k_before = f.k_override.or_else(|| load_k(&init_path));

    let sw = Stopwatch::start();
    let k = fit_scale(&train, &params);
    // Golden search ~ dozens of full passes; count as train.len() * 40 evals.
    let n_evals = train.len() as u64 * 40;
    let timing = sw.elapsed();
    assert!(
        (0.05..=2.0).contains(&k) && k > 0.0500001 && k < 1.999999,
        "k* must be interior to [0.05, 2.0], got {k}"
    );
    let val_mse = if val.is_empty() {
        f64::NAN
    } else {
        mse(&val, &params, k)
    };
    let report = json!({
        "job": "krefit",
        "init": init_path.display().to_string(),
        "param_hash": params.hash_hex(),
        "k_before": k_before,
        "k": k,
        "delta_k": k_before.map(|b| k - b),
        "mse_val": val_mse,
        "values": params_to_map(&params),
        "timing": timing.to_json(n_evals),
    });
    write_json(&out, &report);
}

// --- readouts ---------------------------------------------------------------

fn cmd_readouts(args: &[String]) {
    let f = parse_flags(args);
    let models_spec = f
        .models
        .clone()
        .unwrap_or_else(|| usage("readouts requires --models id=path,..."));
    let out = f
        .paths
        .out
        .clone()
        .unwrap_or_else(|| PathBuf::from("tune/out/readouts.json"));
    let (train, val, _) = load_train_val(&f);
    if val.is_empty() {
        usage("readouts requires --val");
    }
    let suite = f
        .paths
        .decision_suite
        .as_ref()
        .map(|p| load_suite_epd(p))
        .unwrap_or_else(|| {
            let p = PathBuf::from("tune/data/suite_1k.epd");
            if p.exists() {
                load_suite_epd(&p)
            } else {
                Vec::new()
            }
        });

    let mut models: Vec<(String, Params, f64)> = Vec::new();
    for part in models_spec.split(',') {
        let (id, path) = part
            .split_once('=')
            .unwrap_or_else(|| usage("--models entries must be id=path"));
        let p = load_params(Path::new(path));
        let k = load_k(Path::new(path)).unwrap_or_else(|| fit_scale(&train, &p));
        models.push((id.to_string(), p, k));
    }
    if models.len() < 2 {
        usage("readouts needs at least v0_1 and one fitted model");
    }
    let (v01_id, v01_params, k_v01) = &models[0];
    if v01_id != "v0_1" {
        eprintln!("warning: first model is '{v01_id}', expected 'v0_1'");
    }

    let sw = Stopwatch::start();
    let mut reports = BTreeMap::new();
    let mut any_trip = false;
    for (id, params, k) in models.iter().skip(1) {
        let chi0 = if id == "fit1" {
            // Prefer a dedicated chi0 file if present next to fit1.
            None
        } else {
            None
        };
        let guard = run_collapse_guard(
            &train, &val, &suite, v01_params, *k_v01, params, *k, chi0, id,
        );
        print_trigger_table(&guard);
        any_trip |= guard.tripped;
        let rounded = round_params(params, &table::tuned());
        reports.insert(
            id.clone(),
            json!({
                "param_hash": params.hash_hex(),
                "k": k,
                "mse_val": mse(&val, params, *k),
                "collapse_guard": guard.report,
                "tripped": guard.tripped,
                "rounded": {
                    "values": params_to_map(&rounded),
                    "material_ordering_ok": material_ordering_ok(&rounded),
                    "param_hash": rounded.hash_hex(),
                },
                "term_std": term_stds(&val, params),
            }),
        );
    }
    // Also record v0.1 baseline stats.
    reports.insert(
        v01_id.clone(),
        json!({
            "param_hash": v01_params.hash_hex(),
            "k": k_v01,
            "mse_val": mse(&val, v01_params, *k_v01),
            "term_std": term_stds(&val, v01_params),
        }),
    );
    let timing = sw.elapsed();
    let report = json!({
        "job": "readouts",
        "models": models_spec,
        "suite_n": suite.len(),
        "STOP_SHIP": any_trip,
        "reports": reports,
        "timing": timing.to_json(0),
    });
    write_json(&out, &report);
}

// --- lossgrad (timing probe) ------------------------------------------------

fn cmd_lossgrad(args: &[String]) {
    let f = parse_flags(args);
    let at = f
        .paths
        .at
        .clone()
        .unwrap_or_else(|| usage("lossgrad requires --at"));
    let out = f
        .paths
        .out
        .clone()
        .unwrap_or_else(|| PathBuf::from("tune/out/lossgrad_v0_1.json"));
    let (train, _, _) = load_train_val(&f);
    let params = load_params(&at);
    let k = f
        .k_override
        .or_else(|| load_k(&at))
        .unwrap_or_else(|| fit_scale(&train, &params));
    let active = if let Some(path) = &f.paths.freezes {
        load_freezes(path).active
    } else {
        table::tuned().to_vec()
    };
    let analytic = analytic_for(&active);

    let sw = Stopwatch::start();
    let loss = mse(&train, &params, k);
    let g = grad::gradient(&train, &params, k, &params, 0.0, &active, &analytic);
    // Loss = 1 pass; gradient ≈ 1 feature pass + 2*FD passes over train for FD knobs.
    let n_fd = active.iter().filter(|n| !analytic.contains(n)).count();
    let n_evals = train.len() as u64 * (2 + 2 * n_fd as u64);
    let timing = sw.elapsed();

    let mut hasher = DefaultHasher::new();
    for x in &g {
        x.to_bits().hash(&mut hasher);
    }
    let report = json!({
        "job": "lossgrad",
        "at": at.display().to_string(),
        "param_hash": params.hash_hex(),
        "k": k,
        "n": train.len(),
        "loss": loss,
        "loss_bits_hex": format!("{:016x}", loss.to_bits()),
        "grad_hash": format!("{:016x}", hasher.finish()),
        "grad_dim": g.len(),
        "active": active,
        "timing": timing.to_json(n_evals),
    });
    write_json(&out, &report);
    println!(
        "loss={loss:.10} bits={:016x} us/eval={:.3}",
        loss.to_bits(),
        timing.to_json(n_evals)["us_per_eval"]
            .as_f64()
            .unwrap_or(f64::NAN)
    );
}

// --- check-numerics / materialize (unchanged behaviour) ---------------------

fn cmd_dump_defaults(args: &[String]) {
    let f = parse_flags(args);
    let out = f
        .paths
        .out
        .unwrap_or_else(|| PathBuf::from("tune/configs/v0_1_params.json"));
    let p = Params::default();
    write_params_file(&out, &p, None).expect("write defaults");
    println!("wrote {} hash={}", out.display(), p.hash_hex());
}

fn cmd_gradient_gate(args: &[String]) {
    let f = parse_flags(args);
    let (train, _, _) = load_train_val(&f);
    let at = f.paths.at.clone();
    let params = at.as_ref().map(|p| load_params(p)).unwrap_or_default();
    let k = f
        .k_override
        .or_else(|| at.as_ref().and_then(|p| load_k(p)))
        .unwrap_or_else(|| fit_scale(&train, &params));
    let n = GATE_N.min(train.len());
    let out = f
        .paths
        .out
        .unwrap_or_else(|| PathBuf::from("tune/out/gradient_gate.json"));
    let sw = Stopwatch::start();
    let analytic = nabla_tune::grad::gradient_gate(&train[..n], &params, k, table::analytic());
    let timing = sw.elapsed();
    let report = json!({
        "job": "gradient_gate",
        "n": n,
        "k": k,
        "param_hash": params.hash_hex(),
        "analytic_pass": analytic,
        "n_analytic": analytic.len(),
        "timing": timing.to_json(n as u64 * 50),
    });
    write_json(&out, &report);
}

fn cmd_check_numerics(args: &[String]) {
    let f = parse_flags(args);
    let epd = f
        .paths
        .epd
        .unwrap_or_else(|| usage("check-numerics requires --epd"));
    let dump = f
        .paths
        .dump_path
        .unwrap_or_else(|| PathBuf::from("tune/out/numerics/sqerrs.bin"));
    let samples = load_epd(epd.to_str().unwrap());
    if samples.is_empty() {
        usage("empty EPD");
    }
    let params = Params::default();
    let k = fit_scale(&samples, &params);
    let errs = sqerrs_with_config(&samples, &params, k, &EVAL_L1);
    let m = mse(&samples, &params, k);
    if let Some(parent) = dump.parent() {
        let _ = fs::create_dir_all(parent);
    }
    {
        let mut file = fs::File::create(&dump).expect("create dump");
        for e in &errs {
            file.write_all(&e.to_le_bytes()).expect("write");
        }
    }
    let active = table::tuned();
    let analytic = table::analytic();
    let g = grad::gradient(&samples, &params, k, &params, 0.0, &active, &analytic);
    let mut hasher = DefaultHasher::new();
    for x in &g {
        x.to_bits().hash(&mut hasher);
    }
    let meta = json!({
        "n": samples.len(),
        "k": k,
        "mse": m,
        "mse_bits": m.to_bits(),
        "grad_sha256": format!("{:016x}", hasher.finish()),
        "threads": std::env::var("RAYON_NUM_THREADS").unwrap_or_else(|_| "default".into()),
        "dump": dump.display().to_string(),
    });
    write_json(&dump.with_extension("json"), &meta);
    println!("{}", serde_json::to_string_pretty(&meta).unwrap());
}

fn cmd_materialize(args: &[String]) {
    let f = parse_flags(args);
    let c = f
        .paths
        .candidates
        .unwrap_or_else(|| usage("materialize-dataset requires --candidates"));
    let dest = f
        .paths
        .out_dir
        .unwrap_or_else(|| PathBuf::from("tune/data"));
    let man = materialize_dataset(
        &c,
        &dest,
        f.seed,
        f.target_quiet,
        f.paths.exclusions.as_deref(),
        f.paths.suite_pool.as_deref(),
        f.suite_size,
    );
    println!("{}", serde_json::to_string_pretty(&man).unwrap());
}

fn term_stds(samples: &[Sample], params: &Params) -> BTreeMap<&'static str, f64> {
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
        acc.insert(*name, var.sqrt());
    }
    acc
}

#[allow(dead_code)]
fn write_v0_1_params(path: &Path) {
    let p = Params::default();
    let _ = write_params_file(path, &p, None);
}

fn usage(msg: &str) -> ! {
    eprintln!("error: {msg}");
    process::exit(2);
}
