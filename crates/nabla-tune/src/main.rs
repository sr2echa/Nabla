//! Fan-out Stage-A jobs for Nabla Texel tuning (plan v2.3 / pin23).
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
use nabla_tune::gradcheck::{self, GradcheckInput, M4Thresholds};
use nabla_tune::hessian::{self, GAUGE_RULE, dump_to_json, gauge_fix};
use nabla_tune::loss::{EVAL_L1, Sample, fit_scale, mse, sqerrs_with_config};
use nabla_tune::params_io::{
    load_freezes, load_k, load_params, params_to_map, write_json, write_params_file,
};
use nabla_tune::sample::{
    self, ALGORITHM, DEFAULT_SEED, REF_INDEX_SHA256, index_sha256, materialize_sample,
    sample_indices, take_seeded_sample,
};
use nabla_tune::table;
use nabla_tune::timing::Stopwatch;
use nabla_tune::triggers::{
    material_ordering_ok, print_trigger_table, round_params, run_collapse_guard,
};
use nalgebra::DMatrix;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

const DEFAULT_HESSIAN_N: usize = 100_000;
const DEFAULT_GRAD_N: usize = 100_000;
const GATE_N: usize = 10_000;
const PREFIX_HESSIAN_ROWS_SHA256: &str =
    "d228ef8efcb0f164d2aa481b0e69bd85db90c6b2ea780dd5da6cabd235fd8df8";

fn main() {
    let mut args: Vec<String> = env::args().skip(1).collect();
    if args.is_empty() || args.iter().any(|a| a == "-h" || a == "--help") {
        print_help();
        return;
    }
    let _ = table::load();

    let cmd = args.remove(0);
    // §9: only final-report may accept --test.
    if cmd != "final-report" && args.iter().any(|a| a == "--test") {
        usage(&format!(
            "subcommand '{cmd}' must not read --test (barred except final-report)"
        ));
    }
    match cmd.as_str() {
        "hessian" => cmd_hessian(&args),
        "fit" => cmd_fit(&args),
        "polish" => cmd_polish(&args),
        "krefit" => cmd_krefit(&args),
        "readouts" => cmd_readouts(&args),
        "lossgrad" => cmd_lossgrad(&args),
        "gradcheck" => cmd_gradcheck(&args),
        "final-report" => cmd_final_report(&args),
        "dump-defaults" => cmd_dump_defaults(&args),
        "check-numerics" => cmd_check_numerics(&args),
        "materialize-dataset" => cmd_materialize(&args),
        "gradient-gate" => cmd_gradient_gate(&args),
        "--check-numerics" => {
            args.insert(0, "--check-numerics".into());
            cmd_check_numerics(&args);
        }
        "--materialize-dataset" => {
            args.insert(0, "--materialize-dataset".into());
            cmd_materialize(&args);
        }
        other => usage(&format!(
            "unknown command '{other}'; expected hessian|fit|polish|krefit|readouts|lossgrad|gradcheck|final-report|check-numerics|materialize-dataset"
        )),
    }
}

fn print_help() {
    println!(
        "\
Usage:
  nabla-tune hessian --at PARAMS.json --train T --val V [--hessian-sample seeded|prefix] \\
      [--grad-seed S] [--hessian-subsample N] [--dump-hessian PATH] [--out PATH]
  nabla-tune fit --init PARAMS.json --train T --val V --rho R --subsample N|full \\
      [--freezes FREEZES.json] [--no-floors] [--fix chi=0] [--grad-subsample N|full] \\
      [--grad-seed S] [--polish] [--max-iters N] [--out PATH]
  nabla-tune polish --init PARAMS.json --train T --val V --rho R \\
      [--freezes F] [--no-floors] [--out PATH]
  nabla-tune gradcheck --at PARAMS.json --train T --val V --rho R \\
      [--grad-seed S] [--grad-subsample N] [--hessian-dump D.json | --hessian-subsample N] \\
      [--v0-1-full-grad-norm X] [--strict] [--out PATH]
  nabla-tune krefit --init PARAMS.json --train T [--val V] [--out PATH]
  nabla-tune readouts --models v0_1=P0.json,fit1=P1.json,fit2=P2.json \\
      --train T --val V [--decision-suite S] [--freezes F] [--k K] [--out PATH]
  nabla-tune lossgrad --at PARAMS.json --train T [--grad-subsample N|full] [--grad-seed S] [--out PATH]
  nabla-tune final-report --at PARAMS.json --test TEST.epd [--out PATH]
  nabla-tune dump-defaults [--out PATH]
  nabla-tune gradient-gate --train T [--at PARAMS.json] [--out PATH]
  nabla-tune check-numerics --epd SAMPLE [--dump-path PATH]
  nabla-tune materialize-dataset --candidates C --out-dir DIR [...]

--test is accepted only by final-report."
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
    dump_hessian: Option<PathBuf>,
    hessian_dump: Option<PathBuf>,
    candidates: Option<PathBuf>,
    out_dir: Option<PathBuf>,
    exclusions: Option<PathBuf>,
    suite_pool: Option<PathBuf>,
}

struct JobFlags {
    paths: CommonPaths,
    rho: Option<f64>,
    subsample: Option<String>,
    grad_subsample: Option<String>,
    hessian_subsample: usize,
    hessian_sample: String,
    max_iters: usize,
    no_floors: bool,
    polish: bool,
    strict: bool,
    fix: BTreeMap<String, f64>,
    models: Option<String>,
    k_override: Option<f64>,
    seed: u64,
    target_quiet: usize,
    suite_size: usize,
    v01_full_grad_norm: Option<f64>,
}

fn parse_flags(args: &[String]) -> JobFlags {
    let mut f = JobFlags {
        paths: CommonPaths::default(),
        rho: None,
        subsample: None,
        grad_subsample: None,
        hessian_subsample: DEFAULT_HESSIAN_N,
        hessian_sample: "seeded".into(),
        max_iters: adam::MAX_ITERS,
        no_floors: false,
        polish: false,
        strict: false,
        fix: BTreeMap::new(),
        models: None,
        k_override: None,
        seed: DEFAULT_SEED,
        target_quiet: 1_000_000,
        suite_size: DEFAULT_SUITE_SIZE,
        v01_full_grad_norm: None,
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
            "--dump-hessian" => {
                f.paths.dump_hessian = Some(PathBuf::from(next(&mut it, "--dump-hessian")))
            }
            "--hessian-dump" => {
                f.paths.hessian_dump = Some(PathBuf::from(next(&mut it, "--hessian-dump")))
            }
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
            "--grad-subsample" => f.grad_subsample = Some(next(&mut it, "--grad-subsample")),
            "--hessian-subsample" | "--subsample-hess" => {
                f.hessian_subsample = next(&mut it, "--hessian-subsample")
                    .parse()
                    .unwrap_or_else(|_| usage("--hessian-subsample requires usize"))
            }
            "--hessian-sample" => {
                f.hessian_sample = next(&mut it, "--hessian-sample");
                if f.hessian_sample != "seeded" && f.hessian_sample != "prefix" {
                    usage("--hessian-sample must be seeded|prefix");
                }
            }
            "--max-iters" => {
                f.max_iters = next(&mut it, "--max-iters")
                    .parse()
                    .unwrap_or_else(|_| usage("--max-iters requires usize"))
            }
            "--no-floors" => f.no_floors = true,
            "--polish" => f.polish = true,
            "--strict" => f.strict = true,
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
            "--seed" | "--grad-seed" => {
                f.seed = next(&mut it, "--grad-seed")
                    .parse()
                    .unwrap_or_else(|_| usage("--grad-seed requires u64"))
            }
            "--v0-1-full-grad-norm" => {
                f.v01_full_grad_norm = Some(
                    next(&mut it, "--v0-1-full-grad-norm")
                        .parse()
                        .unwrap_or_else(|_| usage("--v0-1-full-grad-norm requires f64")),
                )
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

fn load_train_val(f: &JobFlags) -> (Vec<Sample>, Vec<Sample>) {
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
    (train, val)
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

fn parse_grad_subsample(spec: &Option<String>, n_pool: usize) -> usize {
    match spec.as_deref() {
        None => DEFAULT_GRAD_N.min(n_pool),
        Some("full") => n_pool,
        Some(s) => s
            .parse::<usize>()
            .unwrap_or_else(|_| usage("--grad-subsample requires N|full"))
            .min(n_pool),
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

fn sha256_prefix_rows(train_path: &Path, n: usize) -> String {
    let data =
        fs::read(train_path).unwrap_or_else(|e| panic!("read {}: {e}", train_path.display()));
    let mut hasher = Sha256::new();
    let mut count = 0usize;
    let mut start = 0usize;
    for (i, b) in data.iter().enumerate() {
        if *b == b'\n' {
            hasher.update(&data[start..=i]);
            count += 1;
            start = i + 1;
            if count >= n {
                break;
            }
        }
    }
    hex::encode(hasher.finalize())
}

fn sha256_indexed_rows(train_path: &Path, indices: &[usize]) -> String {
    let data =
        fs::read(train_path).unwrap_or_else(|e| panic!("read {}: {e}", train_path.display()));
    let mut offsets = Vec::new();
    let mut start = 0usize;
    for (i, b) in data.iter().enumerate() {
        if *b == b'\n' {
            offsets.push((start, i + 1));
            start = i + 1;
        }
    }
    if start < data.len() {
        offsets.push((start, data.len()));
    }
    let mut hasher = Sha256::new();
    for &i in indices {
        let (a, b) = offsets[i];
        hasher.update(&data[a..b]);
    }
    hex::encode(hasher.finalize())
}

fn weak_modes_json(modes: &[hessian::WeakMode]) -> Value {
    json!(
        modes
            .iter()
            .map(|m| json!({
                "lambda": m.lambda,
                "abs_over_floor": m.abs_over_floor,
                "top5": m.top5.iter().map(|(n, v)| json!([n, v])).collect::<Vec<_>>(),
            }))
            .collect::<Vec<_>>()
    )
}

fn to_range_scaled(g_raw: &[f64], active: &[&str]) -> Vec<f64> {
    g_raw
        .iter()
        .enumerate()
        .map(|(i, g)| g * f64::from(table::range_width(active[i])))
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
        .unwrap_or_else(|| PathBuf::from("tune/out/hessian.json"));
    let train_path = f
        .paths
        .train
        .clone()
        .unwrap_or_else(|| usage("hessian requires --train"));
    let (train, _val) = load_train_val(&f);
    let params = load_params(&at);
    let k = f
        .k_override
        .or_else(|| load_k(&at))
        .unwrap_or_else(|| fit_scale(&train, &params));
    let candidates = table::tuned();

    let n_req = f.hessian_subsample.min(train.len());
    let (hess_samples, sample_meta, subsample_label, hess_index_sha) = if f.hessian_sample
        == "prefix"
    {
        let rows_sha = sha256_prefix_rows(&train_path, n_req);
        if n_req == 100_000 && rows_sha != PREFIX_HESSIAN_ROWS_SHA256 {
            usage(&format!(
                "prefix hessian sample sha256 mismatch: got {rows_sha}, expected {PREFIX_HESSIAN_ROWS_SHA256}"
            ));
        }
        let meta = json!({
            "mode": "prefix",
            "n_pool": train.len(),
            "n_sample": n_req,
            "hessian_sample_sha256": rows_sha,
            "index_sha256": index_sha256(&(0..n_req).collect::<Vec<_>>()),
        });
        (train[..n_req].to_vec(), meta, "prefix", None::<String>)
    } else {
        let (_refs, meta, indices) = take_seeded_sample(&train, f.seed, n_req);
        let rows_sha = sha256_indexed_rows(&train_path, &indices);
        let samples = materialize_sample(&train, &indices);
        let mut meta_json = meta.to_json();
        meta_json
            .as_object_mut()
            .unwrap()
            .insert("hessian_sample_sha256".into(), json!(rows_sha));
        let idx_sha = meta.index_sha256.clone();
        (samples, meta_json, "seeded", Some(idx_sha))
    };

    println!(
        "hessian @ {} hash={} k={k:.8} n={} sample={subsample_label} (train={})",
        at.display(),
        params.hash_hex(),
        hess_samples.len(),
        train.len()
    );
    let do_dump = f.paths.dump_hessian.is_some();
    let sw = Stopwatch::start();
    let gauge =
        gauge_fix(&hess_samples, &params, k, &candidates, do_dump).unwrap_or_else(|e| usage(&e));
    let n_t = candidates.len();
    let pairs_t = n_t * (n_t - 1) / 2;
    let n_50 = n_t + table::theta_names().len();
    let pairs_50 = n_50 * (n_50 - 1) / 2;
    let n_evals = ((n_t * 2 + pairs_t * 4) * 2 + (n_50 * 2 + pairs_50 * 4)) as u64
        * hess_samples.len() as u64;
    let timing = sw.elapsed();

    println!(
        "frozen ({}): {:?}  active={}  gauge={}  null_tol={:.6e}  noise_raw={:.6e}",
        gauge.frozen.len(),
        gauge.frozen,
        gauge.active.len(),
        gauge.gauge_rule,
        gauge.null_tol,
        gauge.noise_floor_raw
    );
    for (i, e) in gauge.eigenvalues.iter().enumerate() {
        println!("  λ[{i:02}] = {e:.8e}");
    }

    if f.hessian_sample == "seeded" && !gauge.frozen.is_empty() {
        eprintln!(
            "STOP: seeded hessian freeze list is NOT empty: {:?}. Do not commit a freezes file.",
            gauge.frozen
        );
        let report = json!({
            "job": "hessian",
            "error": "seeded_freeze_nonempty",
            "frozen": gauge.frozen,
            "gauge_rule": gauge.gauge_rule,
            "eigenvalues": gauge.eigenvalues,
            "noise_floor": gauge.noise_floor,
            "noise_floor_raw": gauge.noise_floor_raw,
            "max_abs_eig": gauge.max_abs_eig,
            "grad_subsample": sample_meta,
        });
        write_json(&out, &report);
        process::exit(3);
    }

    let mut report = json!({
        "job": "hessian",
        "at": at.display().to_string(),
        "param_hash": params.hash_hex(),
        "k": k,
        "subsample": hess_samples.len(),
        "hessian_sample": subsample_label,
        "grad_subsample": sample_meta,
        "index_sha256": hess_index_sha,
        "gauge_rule": gauge.gauge_rule,
        "null_tol": gauge.null_tol,
        "max_abs_eig": gauge.max_abs_eig,
        "noise_floor": gauge.noise_floor,
        "noise_floor_raw": gauge.noise_floor_raw,
        "fd_quality_fail": gauge.fd_quality_fail,
        "fd_step_used": gauge.fd_step_used,
        "frozen": gauge.frozen,
        "active": gauge.active,
        "eigenvalues": gauge.eigenvalues,
        "negative_evals": gauge.negative_evals,
        "n_negative": gauge.n_negative,
        "n_negative_above_floor": gauge.n_negative_above_floor,
        "cond_before": gauge.cond_before,
        "cond_after": gauge.cond_after,
        "most_negative5_top": gauge.most_negative5_top,
        "weak_modes": weak_modes_json(&gauge.weak_modes),
        "report_50_eigenvalues": gauge.report_50_eigenvalues,
        "report_50_weak_eigenvectors": gauge.report_50_weak_eigenvectors,
        "values": params_to_map(&params),
        "timing": timing.to_json(n_evals),
    });

    if let Some(dump_path) = &f.paths.dump_hessian {
        let dump = gauge.dump.as_ref().expect("dump requested");
        let rows_sha = report["grad_subsample"]["hessian_sample_sha256"]
            .as_str()
            .unwrap_or("");
        let dump_json = dump_to_json(
            dump,
            &params.hash_hex(),
            k,
            hess_samples.len(),
            rows_sha,
            subsample_label,
            json!({
                "gauge_rule": GAUGE_RULE,
                "null_tol": gauge.null_tol,
                "max_abs_eig": gauge.max_abs_eig,
                "noise_floor_raw": gauge.noise_floor_raw,
                "fd_quality_fail": gauge.fd_quality_fail,
                "weak_modes": weak_modes_json(&gauge.weak_modes),
                "most_negative5_top": gauge.most_negative5_top,
                "n_negative": gauge.n_negative,
                "n_negative_above_floor": gauge.n_negative_above_floor,
                "report_50_eigenvalues": gauge.report_50_eigenvalues,
                "report_50_weak_eigenvectors": gauge.report_50_weak_eigenvectors,
                "frozen": gauge.frozen,
                "active": gauge.active,
            }),
        );
        write_json(dump_path, &dump_json);
        report.as_object_mut().unwrap().insert(
            "dump_hessian".into(),
            json!(dump_path.display().to_string()),
        );
    }

    write_json(&out, &report);
}

// --- fit / polish -----------------------------------------------------------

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
    let (train, val) = load_train_val(&f);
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
    let train_fit = &train[..n_train];
    let n_grad = parse_grad_subsample(&f.grad_subsample, n_train);
    let pool_label = f
        .subsample
        .as_deref()
        .and_then(|s| if s == "full" { None } else { Some("prefix-n") });

    let (grad_owned, mut grad_meta, _) = {
        let (refs, meta, idx) = take_seeded_sample(train_fit, f.seed, n_grad);
        let owned = refs.iter().map(|s| (*s).clone()).collect::<Vec<_>>();
        (owned, meta, idx)
    };
    if let Some(p) = pool_label {
        grad_meta.pool = Some(p);
    }
    let apply_floors = !f.no_floors;
    println!(
        "fit init={} hash={} k={k:.8} rho={rho} floors={apply_floors} active={} train_n={n_train} grad_n={} seed={} fix={:?}",
        init_path.display(),
        params.hash_hex(),
        active.len(),
        grad_owned.len(),
        f.seed,
        f.fix
    );

    let sw = Stopwatch::start();
    let result = adam::fit(
        train_fit,
        &val,
        &grad_owned,
        &params,
        k,
        &active,
        &analytic,
        rho,
        f.max_iters,
        apply_floors,
    );
    let n_fd = active.iter().filter(|n| !analytic.contains(n)).count();
    let iters = result.trace.len().max(1) as u64;
    let n_evals = iters
        * (n_train as u64
            + val.len() as u64
            + 2 * n_fd as u64 * grad_owned.len() as u64
            + grad_owned.len() as u64);
    let timing = sw.elapsed();

    let mut best_params = result.params;
    let mut polish_block = Value::Null;
    if f.polish {
        let pr = adam::polish(
            train_fit,
            &params,
            &best_params,
            k,
            &active,
            &analytic,
            rho,
            apply_floors,
        );
        polish_block = json!({
            "iters": pr.trace.len().saturating_sub(1),
            "best_iter": pr.best_iter,
            "g_norm_start": pr.g_norm_start,
            "g_norm_best": pr.g_norm_best,
            "stop_reason": pr.stop_reason,
            "trace": pr.trace.iter().map(|t| json!({
                "iter": t.iter, "g_norm": t.g_norm, "wall_s": t.wall_s
            })).collect::<Vec<_>>(),
        });
        best_params = pr.params;
        let polished_path = out.with_file_name("params_polished.json");
        write_params_file(&polished_path, &best_params, Some(k)).ok();
        let polished_meta = json!({
            "param_hash": best_params.hash_hex(),
            "k": k,
            "values": params_to_map(&best_params),
            "polish": polish_block.clone(),
        });
        write_json(&polished_path, &polished_meta);
    }

    let train_mse = mse(train_fit, &best_params, k);
    let val_mse = mse(&val, &best_params, k);
    let report = json!({
        "job": "fit",
        "init": init_path.display().to_string(),
        "init_hash": params.hash_hex(),
        "rho": rho,
        "floors": apply_floors,
        "fix": f.fix,
        "active": active,
        "subsample": n_train,
        "grad_subsample": grad_meta.to_json(),
        "max_iters": f.max_iters,
        "iters_run": result.trace.len(),
        "best_val": result.best_val,
        "mse": { "train": train_mse, "val": val_mse },
        "k": k,
        "param_hash": best_params.hash_hex(),
        "values": params_to_map(&best_params),
        "polish": polish_block,
        "trace": result.trace.iter().map(|t| json!({
            "iter": t.iter, "train_mse": t.train_mse, "val_mse": t.val_mse
        })).collect::<Vec<_>>(),
        "timing": timing.to_json(n_evals),
    });
    write_json(&out, &report);
}

fn cmd_polish(args: &[String]) {
    let mut args = args.to_vec();
    if !args.iter().any(|a| a == "--polish") {
        // polish subcommand implies polish mode
    }
    args.push("--polish".into());
    // Re-use fit with max-iters 0? Better dedicated path:
    let f = parse_flags(&args);
    let init_path = f
        .paths
        .init
        .clone()
        .unwrap_or_else(|| usage("polish requires --init"));
    let rho = f.rho.unwrap_or_else(|| usage("polish requires --rho"));
    let out = f
        .paths
        .out
        .clone()
        .unwrap_or_else(|| PathBuf::from("tune/out/params_polished.json"));
    let (train, val) = load_train_val(&f);
    let _ = val;
    let prior = load_params(&init_path);
    let params = prior.clone();
    let k = f
        .k_override
        .or_else(|| load_k(&init_path))
        .unwrap_or_else(|| fit_scale(&train, &params));
    let active = resolve_active(f.paths.freezes.as_deref(), &f.fix);
    let analytic = analytic_for(&active);
    let apply_floors = !f.no_floors;
    let sw = Stopwatch::start();
    let pr = adam::polish(
        &train,
        &prior,
        &params,
        k,
        &active,
        &analytic,
        rho,
        apply_floors,
    );
    let timing = sw.elapsed();
    let report = json!({
        "job": "polish",
        "init": init_path.display().to_string(),
        "init_hash": params.hash_hex(),
        "param_hash": pr.params.hash_hex(),
        "k": k,
        "rho": rho,
        "floors": apply_floors,
        "active": active,
        "values": params_to_map(&pr.params),
        "polish": {
            "iters": pr.trace.len().saturating_sub(1),
            "best_iter": pr.best_iter,
            "g_norm_start": pr.g_norm_start,
            "g_norm_best": pr.g_norm_best,
            "stop_reason": pr.stop_reason,
            "trace": pr.trace.iter().map(|t| json!({
                "iter": t.iter, "g_norm": t.g_norm, "wall_s": t.wall_s
            })).collect::<Vec<_>>(),
        },
        "timing": timing.to_json(0),
    });
    write_json(&out, &report);
}

// --- gradcheck --------------------------------------------------------------

fn cmd_gradcheck(args: &[String]) {
    let f = parse_flags(args);
    let at = f
        .paths
        .at
        .clone()
        .unwrap_or_else(|| usage("gradcheck requires --at"));
    let rho = f.rho.unwrap_or_else(|| usage("gradcheck requires --rho"));
    let out = f
        .paths
        .out
        .clone()
        .unwrap_or_else(|| PathBuf::from("tune/out/gradcheck.json"));
    let (train, _val) = load_train_val(&f);
    let params = load_params(&at);
    let k = f
        .k_override
        .or_else(|| load_k(&at))
        .unwrap_or_else(|| fit_scale(&train, &params));
    let active = resolve_active(f.paths.freezes.as_deref(), &BTreeMap::new());
    let analytic = analytic_for(&active);

    let n_grad = parse_grad_subsample(&f.grad_subsample, train.len());
    let (grad_owned, grad_meta, _) = {
        let (refs, meta, idx) = take_seeded_sample(&train, f.seed, n_grad);
        let owned: Vec<Sample> = refs.iter().map(|s| (*s).clone()).collect();
        (owned, meta, idx)
    };

    let thresholds = {
        let path = PathBuf::from("tune/configs/m4_thresholds.json");
        if path.exists() {
            let text = fs::read_to_string(&path).unwrap();
            let v: Value = serde_json::from_str(&text).unwrap();
            if v.get("coordinates").and_then(|x| x.as_str()) != Some("both") {
                usage("m4_thresholds.json must have coordinates == \"both\"");
            }
            M4Thresholds::from_json(&v)
        } else {
            M4Thresholds::default()
        }
    };

    println!(
        "gradcheck @ {} hash={} k={k:.8} rho={rho} n_full={} n_100k={}",
        at.display(),
        params.hash_hex(),
        train.len(),
        grad_owned.len()
    );

    let sw = Stopwatch::start();
    // Loss-only gradients (rho=0), raw then convert to range-scaled.
    let g_full_raw = grad::gradient(&train, &params, k, &params, 0.0, &active, &analytic);
    let g_100k_raw = grad::gradient(&grad_owned, &params, k, &params, 0.0, &active, &analytic);
    let g_full_rs = to_range_scaled(&g_full_raw, &active);
    let g_100k_rs = to_range_scaled(&g_100k_raw, &active);

    let (h_rs, noise_floor_rs, hess_source) = if let Some(dump_path) = &f.paths.hessian_dump {
        let text = fs::read_to_string(dump_path).expect("read hessian dump");
        let v: Value = serde_json::from_str(&text).expect("parse hessian dump");
        let coarse = v.get("coarse").and_then(|x| x.as_array()).expect("coarse");
        let n = active.len();
        let mut h = DMatrix::<f64>::zeros(n, n);
        // Dump is over all 46 tuned names; map to active subset if needed.
        let dump_names: Vec<&str> = v
            .get("names")
            .and_then(|x| x.as_array())
            .map(|a| a.iter().filter_map(|x| x.as_str()).collect())
            .unwrap_or_default();
        let idx: Vec<usize> = active
            .iter()
            .map(|name| {
                dump_names
                    .iter()
                    .position(|n| n == name)
                    .unwrap_or_else(|| usage(&format!("dump missing {name}")))
            })
            .collect();
        for (a, &ia) in idx.iter().enumerate() {
            for (b, &ib) in idx.iter().enumerate() {
                h[(a, b)] = coarse[ia][ib].as_f64().unwrap();
            }
        }
        let nf = v
            .get("noise_floor")
            .and_then(|x| x.as_f64())
            .unwrap_or(thresholds.nf_ref);
        (h, nf, format!("hessian-dump:{}", dump_path.display()))
    } else {
        let n_hess = f.hessian_subsample.min(train.len());
        let (_refs, _meta, indices) = take_seeded_sample(&train, f.seed, n_hess);
        let samples = materialize_sample(&train, &indices);
        let gauge = gauge_fix(&samples, &params, k, &active, true).unwrap_or_else(|e| usage(&e));
        let dump = gauge.dump.expect("dump");
        (dump.coarse, gauge.noise_floor_raw, "computed-seeded".into())
    };
    let timing = sw.elapsed();

    let result = gradcheck::run_gradcheck(GradcheckInput {
        names: &active,
        g_full_rs: &g_full_rs,
        g_100k_rs: &g_100k_rs,
        h_rs: &h_rs,
        noise_floor_rs,
        noise_floor_raw: None,
        rho,
        thresholds,
        v01_full_grad_norm: f.v01_full_grad_norm,
    });

    let mut report = result.report;
    report
        .as_object_mut()
        .unwrap()
        .insert("at_hash".into(), json!(params.hash_hex()));
    report.as_object_mut().unwrap().insert("k".into(), json!(k));
    report
        .as_object_mut()
        .unwrap()
        .insert("grad_subsample".into(), grad_meta.to_json());
    report
        .as_object_mut()
        .unwrap()
        .insert("hessian_source".into(), json!(hess_source));
    report
        .as_object_mut()
        .unwrap()
        .insert("timing".into(), timing.to_json(0));
    write_json(&out, &report);
    if f.strict && !result.pass {
        process::exit(2);
    }
}

// --- krefit / readouts / lossgrad / final-report ---------------------------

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
    let (train, val) = load_train_val(&f);
    let params = load_params(&init_path);
    let k_before = f.k_override.or_else(|| load_k(&init_path));

    let sw = Stopwatch::start();
    let k = fit_scale(&train, &params);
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
    let (train, val) = load_train_val(&f);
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
        let chi0 = None;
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
    let (train, _) = load_train_val(&f);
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

    let n_grad = parse_grad_subsample(&f.grad_subsample, train.len());
    let use_sub = f.grad_subsample.is_some() && n_grad < train.len();
    let (grad_samples_owned, grad_meta) = if use_sub || f.grad_subsample.is_some() {
        let (refs, meta, _) = take_seeded_sample(&train, f.seed, n_grad);
        let owned: Vec<Sample> = refs.iter().map(|s| (*s).clone()).collect();
        (Some(owned), Some(meta))
    } else {
        (None, None)
    };
    let grad_slice: &[Sample] = match &grad_samples_owned {
        Some(v) => v.as_slice(),
        None => &train,
    };

    let sw = Stopwatch::start();
    let loss = mse(&train, &params, k);
    let g = grad::gradient(grad_slice, &params, k, &params, 0.0, &active, &analytic);
    let n_fd = active.iter().filter(|n| !analytic.contains(n)).count();
    let n_evals = grad_slice.len() as u64 * (2 + 2 * n_fd as u64);
    let timing = sw.elapsed();

    let mut hasher = DefaultHasher::new();
    for x in &g {
        x.to_bits().hash(&mut hasher);
    }
    let mut report = json!({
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
    if let Some(meta) = grad_meta {
        report
            .as_object_mut()
            .unwrap()
            .insert("grad_subsample".into(), meta.to_json());
    }
    write_json(&out, &report);
    println!(
        "loss={loss:.14} bits={:016x} us/eval={:.3}",
        loss.to_bits(),
        timing.to_json(n_evals)["us_per_eval"]
            .as_f64()
            .unwrap_or(f64::NAN)
    );
}

fn cmd_final_report(args: &[String]) {
    let f = parse_flags(args);
    let at = f
        .paths
        .at
        .clone()
        .unwrap_or_else(|| usage("final-report requires --at"));
    let test_path = f
        .paths
        .test
        .clone()
        .unwrap_or_else(|| usage("final-report requires --test"));
    let out = f
        .paths
        .out
        .clone()
        .unwrap_or_else(|| PathBuf::from("tune/out/final_report.json"));
    let params = load_params(&at);
    let test = load_epd(test_path.to_str().unwrap());
    let k = f
        .k_override
        .or_else(|| load_k(&at))
        .unwrap_or_else(|| fit_scale(&test, &params));
    let mse_test = mse(&test, &params, k);
    let report = json!({
        "job": "final-report",
        "at": at.display().to_string(),
        "param_hash": params.hash_hex(),
        "k": k,
        "n_test": test.len(),
        "mse_test": mse_test,
        "v2_1_reference": {
            "mse_test_before": 0.17781375,
            "mse_test_after": 0.17266155,
        },
    });
    write_json(&out, &report);
}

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
    let (train, _) = load_train_val(&f);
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

fn usage(msg: &str) -> ! {
    eprintln!("error: {msg}");
    process::exit(2);
}

#[allow(dead_code)]
fn _keep_sample_symbols() {
    let _ = (
        ALGORITHM,
        REF_INDEX_SHA256,
        sample_indices,
        sample::DEFAULT_SEED,
    );
}
