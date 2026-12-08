//! Texel tuner v2.1 for Nabla energy coefficients.
//!
//! Table-driven knobs, f64 Brier loss, analytic/FD gradients, Hessian
//! gauge-fixing, Adam + ρ screen, collapse-guard triggers. Prints a Rust
//! diff for `Params::default` and writes `tune/out/params.json`; never edits
//! `params.rs`.

use std::collections::BTreeMap;
use std::env;
use std::fs;
use std::path::{Path, PathBuf};
use std::process;

use nabla_core::{Params, evaluate};
use nabla_tune::adam::{self, AdamResult};
use nabla_tune::dataset::{
    self, DEFAULT_SUITE_SIZE, load_epd, load_suite, load_suite_epd, materialize_dataset,
};
use nabla_tune::grad::{self, gradient_gate};
use nabla_tune::hessian::{self, gauge_fix};
use nabla_tune::loss::{EVAL_L1, Sample, fit_scale, mse, project};
use nabla_tune::table;
use nabla_tune::triggers::{
    CollapseReport, material_ordering_ok, print_trigger_table, round_params, run_collapse_guard,
};
use serde_json::json;

const DEFAULT_SEED: u64 = 20261208;
const DEFAULT_GRAD_SUBSAMPLE: usize = 100_000;
const DEFAULT_HESSIAN_SUBSAMPLE: usize = 100_000;
const GATE_SUBSAMPLE: usize = 10_000;
const RHO_SCREEN_N: usize = 200_000;
const RHO_SCREEN_ITERS: usize = 40;
const RHO_GRID: &[f64] = &[1e-4, 1e-3];

fn main() {
    let mut epd: Option<String> = None;
    let mut train_path: Option<String> = None;
    let mut val_path: Option<String> = None;
    let mut test_path: Option<String> = None;
    let mut suite: Option<PathBuf> = None;
    let mut out_dir = PathBuf::from("tune/out");
    let mut seed = DEFAULT_SEED;
    let mut materialize = false;
    let mut candidates: Option<PathBuf> = None;
    let mut target_quiet: usize = 1_000_000;
    let mut verify_twice = false;
    let mut max_iters = adam::MAX_ITERS;
    let mut grad_subsample = DEFAULT_GRAD_SUBSAMPLE;
    let mut hessian_subsample = DEFAULT_HESSIAN_SUBSAMPLE;
    let mut exclusions: Option<PathBuf> = None;
    let mut suite_pool: Option<PathBuf> = None;
    let mut suite_size: usize = DEFAULT_SUITE_SIZE;
    let mut decision_suite: Option<PathBuf> = None;
    let mut check_numerics = false;
    let mut dump_path: Option<PathBuf> = None;

    let mut args = env::args().skip(1);
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--epd" => epd = Some(need(&mut args, "--epd")),
            "--train" => train_path = Some(need(&mut args, "--train")),
            "--val" => val_path = Some(need(&mut args, "--val")),
            "--test" => test_path = Some(need(&mut args, "--test")),
            "--suite" => suite = Some(PathBuf::from(need(&mut args, "--suite"))),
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
                let _ = need(&mut args, "--sample-size");
            }
            "--exclusions" => exclusions = Some(PathBuf::from(need(&mut args, "--exclusions"))),
            "--suite-pool" => suite_pool = Some(PathBuf::from(need(&mut args, "--suite-pool"))),
            "--suite-size" => {
                suite_size = need(&mut args, "--suite-size")
                    .parse()
                    .unwrap_or_else(|_| usage("--suite-size requires usize"));
            }
            "--decision-suite" => {
                decision_suite = Some(PathBuf::from(need(&mut args, "--decision-suite")));
            }
            "--check-numerics" => check_numerics = true,
            "--dump-path" => dump_path = Some(PathBuf::from(need(&mut args, "--dump-path"))),
            "--verify-twice" => verify_twice = true,
            "--max-iters" => {
                max_iters = need(&mut args, "--max-iters")
                    .parse()
                    .unwrap_or_else(|_| usage("--max-iters requires usize"));
            }
            "--grad-subsample" => {
                grad_subsample = need(&mut args, "--grad-subsample")
                    .parse()
                    .unwrap_or_else(|_| usage("--grad-subsample requires usize"));
            }
            "--hessian-subsample" => {
                hessian_subsample = need(&mut args, "--hessian-subsample")
                    .parse()
                    .unwrap_or_else(|_| usage("--hessian-subsample requires usize"));
            }
            "--help" | "-h" => {
                println!(
                    "Usage:\n  \
                     nabla-tune --train T --val V [--test T] [--out-dir DIR] [--decision-suite EPD]\n  \
                     nabla-tune --suite DIR [--out-dir DIR]\n  \
                     nabla-tune --epd SAMPLE [--verify-twice]\n  \
                     nabla-tune --materialize-dataset --candidates C --out-dir DIR \\\n    \
                       [--exclusions FENS] [--suite-pool CANDS] [--suite-size N]"
                );
                return;
            }
            other => usage(&format!("unknown argument: {other}")),
        }
    }

    // Ensure the committed table is loadable before any heavy work.
    let _ = table::load();

    if check_numerics {
        let path = epd.unwrap_or_else(|| usage("--check-numerics needs --epd"));
        let dump = dump_path.unwrap_or_else(|| out_dir.join("sqerrs.bin"));
        run_check_numerics(&path, &dump);
        return;
    }

    if materialize {
        let c = candidates.unwrap_or_else(|| usage("--materialize-dataset needs --candidates"));
        let dest = if out_dir.as_path() == Path::new("tune/out") {
            PathBuf::from("tune/data")
        } else {
            out_dir
        };
        let man = materialize_dataset(
            &c,
            &dest,
            seed,
            target_quiet,
            exclusions.as_deref(),
            suite_pool.as_deref(),
            suite_size,
        );
        println!("{}", serde_json::to_string_pretty(&man).unwrap());
        return;
    }

    let (train, val, test) = if let Some(dir) = suite {
        load_suite(&dir)
    } else if let (Some(tr), Some(va)) = (train_path, val_path) {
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
        usage("provide --train/--val, --suite, or --epd");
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

    run_pipeline(
        &train,
        &val,
        &test,
        &out_dir,
        max_iters,
        grad_subsample,
        hessian_subsample,
        verify_twice,
        decision_suite.as_deref(),
    );
}

#[allow(clippy::too_many_arguments)]
fn run_pipeline(
    train: &[Sample],
    val: &[Sample],
    test: &[Sample],
    out_dir: &Path,
    max_iters: usize,
    grad_subsample: usize,
    hessian_subsample: usize,
    verify_twice: bool,
    decision_suite: Option<&Path>,
) {
    let defaults = Params::default();
    let candidates = table::tuned();
    println!(
        "table: {} tuned / {} frozen; {} A / {} FD",
        candidates.len(),
        table::frozen().len(),
        table::analytic().len(),
        table::finite_diff().len()
    );

    println!("=== fit logistic scale k ===");
    let mut k = fit_scale(train, &defaults);
    let k_v01 = k;
    println!("fitted logistic scale k = {k:.8}");

    // Gradient gate at v0.1 on 10k.
    let gate_n = GATE_SUBSAMPLE.min(train.len());
    println!("=== gradient_gate @ v0.1 on n={gate_n} ===");
    let mut analytic_set = gradient_gate(&train[..gate_n], &defaults, k, table::analytic());

    // Hessian @ v0.1 → freezes.
    let hess_n = hessian_subsample.min(train.len());
    println!("=== Hessian @ v0.1 on n={hess_n} ===");
    let gauge = gauge_fix(&train[..hess_n], &defaults, k, &candidates);
    println!("noise floor: {:.6e}", gauge.noise_floor);
    println!("condition number before freeze: {:.6e}", gauge.cond_before);
    println!("condition number after freeze:  {:.6e}", gauge.cond_after);
    println!(
        "frozen by Hessian ({}): {:?}",
        gauge.frozen.len(),
        gauge.frozen
    );
    if !gauge.negative_evals.is_empty() {
        println!(
            "negative eigenvalues ({}): {:?}",
            gauge.negative_evals.len(),
            gauge.negative_evals
        );
    }
    println!("eigenvalues (ascending, {}):", gauge.eigenvalues.len());
    for (i, e) in gauge.eigenvalues.iter().enumerate() {
        println!("  λ[{i:02}] = {e:.8e}");
    }
    println!(
        "report-only 50×50 eigenvalues ({}): first/last = {:.6e} / {:.6e}",
        gauge.report_50_eigenvalues.len(),
        gauge.report_50_eigenvalues.first().copied().unwrap_or(0.0),
        gauge.report_50_eigenvalues.last().copied().unwrap_or(0.0)
    );
    println!("top components of smallest 5 eigenvectors:");
    for (i, tops) in gauge.smallest5_top.iter().enumerate() {
        let comps: Vec<String> = tops.iter().map(|(n, v)| format!("{n}:{v:.4}")).collect();
        println!("  evec#{i}: {}", comps.join(", "));
    }

    let active: Vec<&str> = gauge.active.clone();
    analytic_set.retain(|n| active.contains(n));
    println!(
        "active parameters: {} (analytic {})",
        active.len(),
        analytic_set.len()
    );

    let grad_n = grad_subsample.min(train.len());
    let grad_samples = &train[..grad_n];
    println!("Adam gradients on fixed train subsample n={grad_n}");

    let train_before = mse(train, &defaults, k);
    let val_before = mse(val, &defaults, k);
    let test_before = if test.is_empty() {
        f64::NAN
    } else {
        mse(test, &defaults, k)
    };
    println!("MSE before: train={train_before:.8} val={val_before:.8} test={test_before:.8}");

    // ρ screen on 200k.
    let screen_n = RHO_SCREEN_N.min(train.len());
    let screen_train = &train[..screen_n];
    let mut best_rho = RHO_GRID[0];
    let mut best_screen = f64::INFINITY;
    for &rho in RHO_GRID {
        println!("=== rho screen rho={rho} on n={screen_n} (max {RHO_SCREEN_ITERS} iters) ===");
        let result = adam::fit(
            screen_train,
            val,
            &screen_train[..grad_n.min(screen_n)],
            &defaults,
            k,
            &active,
            &analytic_set,
            rho,
            RHO_SCREEN_ITERS.min(max_iters),
            true,
        );
        println!("rho={rho}: screen val MSE={:.8}", result.best_val);
        if result.best_val < best_screen {
            best_screen = result.best_val;
            best_rho = rho;
        }
    }
    println!("chosen rho={best_rho} (screen val MSE={best_screen:.8}); shipped fit");

    println!("=== shipped fit rho={best_rho} ===");
    let shipped = adam::fit(
        train,
        val,
        grad_samples,
        &defaults,
        k,
        &active,
        &analytic_set,
        best_rho,
        max_iters,
        true,
    );
    println!("shipped: best val MSE={:.8}", shipped.best_val);

    println!("=== diagnostic fit rho=0 no floors (warm start, ≤100 it) ===");
    let diagnostic = adam::fit(
        train,
        val,
        grad_samples,
        &shipped.params,
        k,
        &active,
        &analytic_set,
        0.0,
        100.min(max_iters),
        false,
    );
    println!("diagnostic: best val MSE={:.8}", diagnostic.best_val);

    println!("=== chi=0 refit (warm start, ≤100 it) ===");
    let mut chi0_start = shipped.params.clone();
    chi0_start.set("chi", 0.0);
    let active_chi0: Vec<&str> = active.iter().copied().filter(|&n| n != "chi").collect();
    let analytic_chi0: Vec<&str> = analytic_set
        .iter()
        .copied()
        .filter(|&n| n != "chi")
        .collect();
    let chi0 = adam::fit(
        train,
        val,
        grad_samples,
        &chi0_start,
        k,
        &active_chi0,
        &analytic_chi0,
        best_rho,
        100.min(max_iters),
        true,
    );
    let mut chi0_params = chi0.params.clone();
    chi0_params.set("chi", 0.0);
    project(&mut chi0_params, &active_chi0, true);
    let val_chi0 = mse(val, &chi0_params, k);
    println!("chi=0 refit val MSE={val_chi0:.8}");

    // Hessian @ optimum (shipped): freeze new near-nulls / continue if negative.
    println!("=== Hessian @ optimum ===");
    let mut shipped = shipped;
    let mut active = active;
    let mut analytic_set = analytic_set;
    let gauge_opt = hessian::gauge_fix(&train[..hess_n], &shipped.params, k, &active);
    println!("opt noise floor: {:.6e}", gauge_opt.noise_floor);
    println!(
        "opt condition before/after: {:.6e} / {:.6e}",
        gauge_opt.cond_before, gauge_opt.cond_after
    );
    println!(
        "opt frozen by Hessian ({}): {:?}",
        gauge_opt.frozen.len(),
        gauge_opt.frozen
    );
    if !gauge_opt.negative_evals.is_empty() {
        println!(
            "opt negative eigenvalues ({}): {:?}",
            gauge_opt.negative_evals.len(),
            gauge_opt.negative_evals
        );
    }
    println!("opt eigenvalues (ascending, {}):", gauge_opt.eigenvalues.len());
    for (i, e) in gauge_opt.eigenvalues.iter().enumerate() {
        println!("  λ_opt[{i:02}] = {e:.8e}");
    }
    println!("opt top components of smallest 5 eigenvectors:");
    for (i, tops) in gauge_opt.smallest5_top.iter().enumerate() {
        let comps: Vec<String> = tops.iter().map(|(n, v)| format!("{n}:{v:.4}")).collect();
        println!("  evec_opt#{i}: {}", comps.join(", "));
    }
    let eig_opt = gauge_opt.eigenvalues.clone();
    let need_opt_refit = !gauge_opt.frozen.is_empty() || !gauge_opt.negative_evals.is_empty();
    if need_opt_refit {
        println!(
            "=== post-optimum freeze/negative refit (≤100 it); new freezes={:?} ===",
            gauge_opt.frozen
        );
        active = gauge_opt.active.clone();
        analytic_set.retain(|n| active.contains(n));
        shipped = adam::fit(
            train,
            val,
            grad_samples,
            &shipped.params,
            k,
            &active,
            &analytic_set,
            best_rho,
            100.min(max_iters),
            true,
        );
        println!("post-opt refit val MSE={:.8}", shipped.best_val);
    }

    println!("=== k refit at shipped params ===");
    let k_before_refit = k;
    k = fit_scale(train, &shipped.params);
    println!(
        "k before Stage A = {k_v01:.8}; after = {k:.8}; Δk = {:+.8}",
        k - k_before_refit
    );
    assert!(
        (0.05..=2.0).contains(&k) && k > 0.0500001 && k < 1.999999,
        "k* must be interior to [0.05, 2.0], got {k}"
    );
    if (k - k_before_refit).abs() / k_before_refit.max(1e-12) > 0.05 {
        println!("=== |Δk|/k > 5%: one more fit pass at new k (≤100 it) ===");
        shipped = adam::fit(
            train,
            val,
            grad_samples,
            &shipped.params,
            k,
            &active,
            &analytic_set,
            best_rho,
            100.min(max_iters),
            true,
        );
        k = fit_scale(train, &shipped.params);
        println!("post-Δk pass: val MSE={:.8} k={k:.8}", shipped.best_val);
    }
    let k_fit1 = k;
    let k_fit2 = fit_scale(train, &diagnostic.params);
    println!("diagnostic k = {k_fit2:.8}");

    let train_after = mse(train, &shipped.params, k);
    let val_after = mse(val, &shipped.params, k);
    let test_after = if test.is_empty() {
        f64::NAN
    } else {
        mse(test, &shipped.params, k)
    };
    println!("MSE after:  train={train_after:.8} val={val_after:.8} test={test_after:.8}");

    let term_std_before = term_stds(val, &defaults);
    let term_std_after = term_stds(val, &shipped.params);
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

    // --- Collapse guard (§6) ---
    let suite_samples = load_decision_suite(decision_suite, out_dir);
    println!("=== collapse-guard (suite n={}) ===", suite_samples.len());
    let guard_fit1 = run_collapse_guard(
        train,
        val,
        &suite_samples,
        &defaults,
        k_v01,
        &shipped.params,
        k_fit1,
        Some(&chi0_params),
        "fit1",
    );
    print_trigger_table(&guard_fit1);

    let guard_fit2 = run_collapse_guard(
        train,
        val,
        &suite_samples,
        &defaults,
        k_v01,
        &diagnostic.params,
        k_fit2,
        None,
        "fit2",
    );
    print_trigger_table(&guard_fit2);

    let stop_ship = guard_fit1.tripped || guard_fit2.tripped;
    println!("STOP_SHIP={}", if stop_ship { "true" } else { "false" });

    // Round shipped params to 1e-3 grid; re-eval; material ordering.
    let rounded = round_params(&shipped.params, &active);
    let val_rounded = mse(val, &rounded, k_fit1);
    let ordering_ok = material_ordering_ok(&rounded);
    println!("rounded val MSE={val_rounded:.8}; material_ordering_ok={ordering_ok}");

    print_rust_diff(&defaults, &shipped.params, &active, &gauge.frozen);
    write_outputs(
        out_dir,
        &defaults,
        &shipped,
        &diagnostic,
        &chi0_params,
        &active,
        &gauge,
        &eig_opt,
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
        hessian_subsample,
        grad_subsample,
        &guard_fit1,
        &guard_fit2,
        stop_ship,
        &rounded,
        val_rounded,
        ordering_ok,
    );

    if verify_twice {
        let m1 = mse(train, &shipped.params, k);
        let m2 = mse(train, &shipped.params, k);
        assert_eq!(
            m1.to_bits(),
            m2.to_bits(),
            "MSE not bit-identical across reruns"
        );
        let g1 = grad::gradient(
            grad_samples,
            &defaults,
            k,
            &defaults,
            0.0,
            &active,
            &analytic_set,
        );
        let g2 = grad::gradient(
            grad_samples,
            &defaults,
            k,
            &defaults,
            0.0,
            &active,
            &analytic_set,
        );
        assert_eq!(g1.len(), g2.len());
        for (a, b) in g1.iter().zip(g2.iter()) {
            assert_eq!(a.to_bits(), b.to_bits(), "gradient not bit-identical");
        }
        println!("verify-twice: bit-identical MSE and gradient OK");
    }
}

fn run_check_numerics(epd: &str, dump_path: &Path) {
    use nabla_tune::loss::{mse, sqerrs_with_config, EVAL_L1};
    use std::collections::hash_map::DefaultHasher;
    use std::hash::{Hash, Hasher};
    use std::io::Write;

    let samples = load_epd(epd);
    if samples.is_empty() {
        usage("--check-numerics: empty EPD");
    }
    let params = Params::default();
    let k = fit_scale(&samples, &params);
    let errs = sqerrs_with_config(&samples, &params, k, &EVAL_L1);
    let m = mse(&samples, &params, k);
    if let Some(parent) = dump_path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    {
        let mut f = fs::File::create(dump_path).expect("create dump");
        for e in &errs {
            f.write_all(&e.to_le_bytes()).expect("write err");
        }
    }
    let active = table::tuned();
    let analytic = table::analytic();
    let g = grad::gradient(&samples, &params, k, &params, 0.0, &active, &analytic);
    let mut hasher = DefaultHasher::new();
    for x in &g {
        x.to_bits().hash(&mut hasher);
    }
    let grad_sha = format!("{:016x}", hasher.finish());
    let meta = json!({
        "n": samples.len(),
        "k": k,
        "mse": m,
        "mse_bits": m.to_bits(),
        "grad_sha256": grad_sha,
        "threads": std::env::var("RAYON_NUM_THREADS").unwrap_or_else(|_| "default".into()),
        "dump": dump_path.display().to_string(),
    });
    let meta_path = dump_path.with_extension("json");
    fs::write(&meta_path, serde_json::to_string_pretty(&meta).unwrap() + "\n").unwrap();
    println!("{}", serde_json::to_string_pretty(&meta).unwrap());
}

fn load_decision_suite(explicit: Option<&Path>, _out_dir: &Path) -> Vec<Sample> {
    let candidates = [
        explicit.map(Path::to_path_buf),
        Some(PathBuf::from("tune/data/suite_1k.epd")),
        Some(dataset::default_exclusions_path().with_file_name("suite_1k.epd")),
    ];
    for path in candidates.into_iter().flatten() {
        if path.exists() {
            println!("decision suite: {}", path.display());
            return load_suite_epd(&path);
        }
    }
    println!("decision suite: none (flip tests skipped / report-only)");
    Vec::new()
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

fn print_rust_diff(old: &Params, new: &Params, active: &[&str], frozen: &[String]) {
    println!("// --- Rust diff for Params::default (tuned only; not auto-applied) ---");
    let _ = (active, frozen);
    for name in table::tuned() {
        let a = old.get(name).unwrap_or(0.0);
        let b = new.get(name).unwrap_or(0.0);
        if (a - b).abs() > 1e-8 {
            let (lo, hi) = Params::range(name).unwrap();
            let mut flags = Vec::new();
            if (b - lo).abs() < 1e-6 || (b - hi).abs() < 1e-6 {
                flags.push("RANGE_BOUND");
            }
            if let Some(floor) = table::floor(name)
                && (b - floor).abs() < 1e-6
            {
                flags.push("FLOOR");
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

#[allow(clippy::too_many_arguments)]
fn write_outputs(
    out_dir: &Path,
    old: &Params,
    shipped: &AdamResult,
    diagnostic: &AdamResult,
    chi0: &Params,
    active: &[&str],
    gauge: &hessian::GaugeResult,
    eig_opt: &[f64],
    k: f64,
    rho: f64,
    train_before: f64,
    val_before: f64,
    test_before: f64,
    train_after: f64,
    val_after: f64,
    test_after: f64,
    val_chi0: f64,
    term_before: &BTreeMap<&str, f64>,
    term_after: &BTreeMap<&str, f64>,
    hessian_subsample: usize,
    grad_subsample: usize,
    guard_fit1: &CollapseReport,
    guard_fit2: &CollapseReport,
    stop_ship: bool,
    rounded: &Params,
    val_rounded: f64,
    ordering_ok: bool,
) {
    fs::create_dir_all(out_dir).expect("out dir");
    let new = &shipped.params;
    let mut tuned = BTreeMap::new();
    for name in Params::NAMES {
        let ov = old.get(name).unwrap_or(0.0);
        let nv = new.get(name).unwrap_or(0.0);
        let status = if table::frozen().contains(name) {
            "always_frozen"
        } else if gauge.frozen.iter().any(|f| f == name) {
            "hessian_frozen"
        } else if active.contains(name) {
            "tuned"
        } else if table::tuned().contains(name) {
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
                "floor": table::floor(name),
            }),
        );
    }
    let mut rounded_map = BTreeMap::new();
    for name in Params::NAMES {
        rounded_map.insert(name.to_string(), rounded.get(name).unwrap_or(0.0));
    }
    let report = json!({
        "k": k,
        "rho": rho,
        "hessian_subsample": hessian_subsample,
        "grad_subsample": grad_subsample,
        "active": active,
        "frozen_hessian": gauge.frozen,
        "eigenvalues_v0_1": gauge.eigenvalues,
        "eigenvalues_opt": eig_opt,
        "report_50_eigenvalues": gauge.report_50_eigenvalues,
        "negative_evals_v0_1": gauge.negative_evals,
        "noise_floor": gauge.noise_floor,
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
            "diagnostic_val": diagnostic.best_val,
            "val_rounded": val_rounded,
        },
        "diagnostic_params_hash": diagnostic.params.hash_hex(),
        "chi0_params_hash": chi0.hash_hex(),
        "term_std_val": {
            "before": term_before,
            "after": term_after,
        },
        "params": tuned,
        "param_hash_old": old.hash_hex(),
        "param_hash_new": new.hash_hex(),
        "trace": shipped.trace.iter().map(|t| json!({
            "iter": t.iter,
            "train_mse": t.train_mse,
            "val_mse": t.val_mse,
        })).collect::<Vec<_>>(),
        "collapse_guard": {
            "fit1": guard_fit1.report,
            "fit2": guard_fit2.report,
            "STOP_SHIP": stop_ship,
        },
        "rounded": {
            "values": rounded_map,
            "val_mse": val_rounded,
            "material_ordering_ok": ordering_ok,
            "param_hash": rounded.hash_hex(),
        },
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
