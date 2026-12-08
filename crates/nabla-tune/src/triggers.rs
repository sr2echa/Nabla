//! Stage A collapse-guard readouts and triggers (plan v2.1 §6).

use nabla_core::params::PHI_0;
use nabla_core::transport;
use nabla_core::{
    EvalConfig, Level, Params, SearchConfig, Term, decide, evaluate, king_diagnostics,
};
use serde_json::{Value, json};
use shakmaty::{Color, Position, Square};

use crate::loss::{EVAL_L1, Sample, fit_scale, mse, mse_with_config, sqerrs_with_config};
use crate::table;

pub const N_BOOT: usize = 2000;
pub const BOOT_SEED: u64 = 20261208;

/// JSON report plus whether any of T-a / T-b / T-c / T-sat tripped.
#[derive(Clone, Debug)]
pub struct CollapseReport {
    pub report: Value,
    pub tripped: bool,
}

#[derive(Clone, Copy, Debug)]
pub struct Ci {
    pub mean: f64,
    pub lo: f64,
    pub hi: f64,
}

impl Ci {
    fn to_json(self) -> Value {
        json!({ "mean": self.mean, "lo95": self.lo, "hi95": self.hi })
    }

    fn includes_zero(self) -> bool {
        self.lo <= 0.0 && self.hi >= 0.0
    }

    fn excludes_zero(self) -> bool {
        !self.includes_zero()
    }
}

fn xorshift(state: &mut u64) -> u64 {
    let mut x = *state;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    *state = x;
    x
}

/// Game-clustered groups: indices of positions sharing a `game_id`.
/// Missing game ids → each position is its own cluster.
pub fn game_clusters(samples: &[Sample]) -> Vec<Vec<usize>> {
    let mut order: Vec<String> = Vec::new();
    let mut map: std::collections::HashMap<String, Vec<usize>> = std::collections::HashMap::new();
    for (i, s) in samples.iter().enumerate() {
        let key = s.game_id.clone().unwrap_or_else(|| format!("__pos_{i}"));
        if let Some(v) = map.get_mut(&key) {
            v.push(i);
        } else {
            order.push(key.clone());
            map.insert(key, vec![i]);
        }
    }
    order
        .into_iter()
        .map(|k| map.remove(&k).expect("cluster"))
        .collect()
}

fn percentile_sorted(sorted: &[f64], p: f64) -> f64 {
    if sorted.is_empty() {
        return f64::NAN;
    }
    let n = sorted.len();
    let idx = ((p * (n as f64 - 1.0)).round() as usize).min(n - 1);
    sorted[idx]
}

/// Bootstrap mean and 95% percentile CI over game-clustered resamples of
/// per-position values (e.g. squared errors or per-position Δ).
pub fn bootstrap_mean_ci(values: &[f64], clusters: &[Vec<usize>], n_boot: usize, seed: u64) -> Ci {
    let n = values.len();
    let point = if n == 0 {
        0.0
    } else {
        values.iter().sum::<f64>() / n as f64
    };
    if clusters.is_empty() || n == 0 {
        return Ci {
            mean: point,
            lo: point,
            hi: point,
        };
    }
    let mut state = seed | 1;
    let mut boots = Vec::with_capacity(n_boot);
    for _ in 0..n_boot {
        let mut sum = 0.0f64;
        let mut count = 0usize;
        for _ in 0..clusters.len() {
            let ci = (xorshift(&mut state) as usize) % clusters.len();
            for &idx in &clusters[ci] {
                sum += values[idx];
                count += 1;
            }
        }
        boots.push(if count == 0 { 0.0 } else { sum / count as f64 });
    }
    boots.sort_by(|a, b| a.total_cmp(b));
    Ci {
        mean: point,
        lo: percentile_sorted(&boots, 0.025),
        hi: percentile_sorted(&boots, 0.975),
    }
}

/// Paired bootstrap of Δ_m and of the ratio R = Δ_m / Δ_v01 with shared draws.
/// Returns `(ci_v01, ci_m, ratio_ci)` where `ratio_ci` is `None` if Δ_v01 CI includes 0.
fn bootstrap_delta_and_ratio(
    delta_v01: &[f64],
    delta_m: &[f64],
    clusters: &[Vec<usize>],
    n_boot: usize,
    seed: u64,
) -> (Ci, Ci, Option<Ci>) {
    debug_assert_eq!(delta_v01.len(), delta_m.len());
    let n = delta_v01.len();
    let point_v = if n == 0 {
        0.0
    } else {
        delta_v01.iter().sum::<f64>() / n as f64
    };
    let point_m = if n == 0 {
        0.0
    } else {
        delta_m.iter().sum::<f64>() / n as f64
    };

    if clusters.is_empty() || n == 0 {
        let ci_v = Ci {
            mean: point_v,
            lo: point_v,
            hi: point_v,
        };
        let ci_m = Ci {
            mean: point_m,
            lo: point_m,
            hi: point_m,
        };
        let ratio = if ci_v.includes_zero() || point_v.abs() < 1e-18 {
            None
        } else {
            let r = point_m / point_v;
            Some(Ci {
                mean: r,
                lo: r,
                hi: r,
            })
        };
        return (ci_v, ci_m, ratio);
    }

    let mut state = seed | 1;
    let mut boots_v = Vec::with_capacity(n_boot);
    let mut boots_m = Vec::with_capacity(n_boot);
    let mut boots_r = Vec::with_capacity(n_boot);
    for _ in 0..n_boot {
        let mut sum_v = 0.0f64;
        let mut sum_m = 0.0f64;
        let mut count = 0usize;
        for _ in 0..clusters.len() {
            let ci = (xorshift(&mut state) as usize) % clusters.len();
            for &idx in &clusters[ci] {
                sum_v += delta_v01[idx];
                sum_m += delta_m[idx];
                count += 1;
            }
        }
        let dv = if count == 0 {
            0.0
        } else {
            sum_v / count as f64
        };
        let dm = if count == 0 {
            0.0
        } else {
            sum_m / count as f64
        };
        boots_v.push(dv);
        boots_m.push(dm);
        if dv.abs() > 1e-18 {
            boots_r.push(dm / dv);
        }
    }
    boots_v.sort_by(|a, b| a.total_cmp(b));
    boots_m.sort_by(|a, b| a.total_cmp(b));
    boots_r.sort_by(|a, b| a.total_cmp(b));
    let ci_v = Ci {
        mean: point_v,
        lo: percentile_sorted(&boots_v, 0.025),
        hi: percentile_sorted(&boots_v, 0.975),
    };
    let ci_m = Ci {
        mean: point_m,
        lo: percentile_sorted(&boots_m, 0.025),
        hi: percentile_sorted(&boots_m, 0.975),
    };
    let ratio = if ci_v.includes_zero() || boots_r.is_empty() {
        None
    } else {
        Some(Ci {
            mean: point_m / point_v,
            lo: percentile_sorted(&boots_r, 0.025),
            hi: percentile_sorted(&boots_r, 0.975),
        })
    };
    (ci_v, ci_m, ratio)
}

fn bootstrap_delta_ci(delta: &[f64], clusters: &[Vec<usize>], n_boot: usize, seed: u64) -> Ci {
    bootstrap_mean_ci(delta, clusters, n_boot, seed)
}

/// One-sided exact McNemar: H1 that treatment (M) has fewer events than control (v0.1).
/// `n01` = event only under v0.1, `n10` = event only under M.
pub fn mcnemar_one_sided(n01: usize, n10: usize) -> f64 {
    let n = n01 + n10;
    if n == 0 {
        return 1.0;
    }
    // P(X <= n10) for X ~ Bin(n, 1/2).
    let mut term = 1.0f64;
    for _ in 0..n {
        term *= 0.5;
    }
    let mut p = 0.0f64;
    for k in 0..=n10 {
        p += term;
        if k == n {
            break;
        }
        term *= (n - k) as f64 / (k + 1) as f64;
    }
    p.clamp(0.0, 1.0)
}

fn cfg_base() -> EvalConfig {
    EVAL_L1
}

fn cfg_king_phi_off() -> EvalConfig {
    let mut c = EVAL_L1;
    c.set_king_phi_enabled(false);
    c
}

fn cfg_terr_off() -> EvalConfig {
    let mut c = EVAL_L1;
    c.set_enabled(Term::Terr, false);
    c
}

fn per_pos_delta(ablated: &[f64], base: &[f64]) -> Vec<f64> {
    ablated
        .iter()
        .zip(base.iter())
        .map(|(a, b)| a - b)
        .collect()
}

fn best_uci(params: &Params, pos: &shakmaty::Chess, level: Level, eval: EvalConfig) -> String {
    let cfg = SearchConfig {
        level,
        temperature: 0.0,
        eval,
        ..SearchConfig::default()
    };
    let d = decide(pos, &[], params, &cfg);
    d.candidates
        .first()
        .map(|c| c.uci.clone())
        .unwrap_or_default()
}

#[derive(Clone, Debug)]
struct FlipCounts {
    n_flip_v01: usize,
    n_flip_m: usize,
    n01: usize,
    n10: usize,
    p: f64,
    trip: bool,
    report_only: bool,
}

fn flip_test(
    suite: &[Sample],
    v01: &Params,
    model: &Params,
    level: Level,
    ablate: impl Fn() -> EvalConfig,
) -> FlipCounts {
    if suite.is_empty() {
        return FlipCounts {
            n_flip_v01: 0,
            n_flip_m: 0,
            n01: 0,
            n10: 0,
            p: 1.0,
            trip: false,
            report_only: true,
        };
    }
    let mut n_flip_v01 = 0usize;
    let mut n_flip_m = 0usize;
    let mut n01 = 0usize;
    let mut n10 = 0usize;
    for s in suite {
        let base_v = best_uci(v01, &s.pos, level, cfg_base());
        let abl_v = best_uci(v01, &s.pos, level, ablate());
        let flip_v = base_v != abl_v;
        let base_m = best_uci(model, &s.pos, level, cfg_base());
        let abl_m = best_uci(model, &s.pos, level, ablate());
        let flip_m = base_m != abl_m;
        if flip_v {
            n_flip_v01 += 1;
        }
        if flip_m {
            n_flip_m += 1;
        }
        match (flip_v, flip_m) {
            (true, false) => n01 += 1,
            (false, true) => n10 += 1,
            _ => {}
        }
    }
    let p = mcnemar_one_sided(n01, n10);
    let report_only = n_flip_v01 < 20;
    let trip = !report_only && (n_flip_m as f64) <= 0.5 * (n_flip_v01 as f64) && p < 0.05;
    FlipCounts {
        n_flip_v01,
        n_flip_m,
        n01,
        n10,
        p,
        trip,
        report_only,
    }
}

fn terr_sat_share(samples: &[Sample], params: &Params) -> f64 {
    if samples.is_empty() {
        return 0.0;
    }
    let mut sat = 0usize;
    let mut total = 0usize;
    for s in samples {
        let fields = transport::compute(s.pos.board(), params);
        for sq in Square::ALL {
            let dphi = (fields.influence(Color::White, sq) - fields.influence(Color::Black, sq))
                .abs()
                / PHI_0;
            if dphi > 2.0 {
                sat += 1;
            }
            total += 1;
        }
    }
    sat as f64 / total as f64
}

/// Legacy proxy (information only): king term changes by <1% when `d_max` is
/// doubled. Does **not** enter `trip_sat`.
pub fn king_sat_share_proxy(samples: &[Sample], params: &Params) -> f64 {
    if samples.is_empty() {
        return 0.0;
    }
    let mut sat = 0usize;
    for s in samples {
        let e1 = evaluate(&s.pos, params, &EVAL_L1).king;
        let mut p2 = params.clone();
        p2.d_max = params.d_max * 2.0;
        let e2 = evaluate(&s.pos, &p2, &EVAL_L1).king;
        let denom = e1.abs().max(1e-12);
        if ((e2 - e1).abs() / denom) < 0.01 && e1.abs() > 1e-9 {
            sat += 1;
        }
    }
    sat as f64 / samples.len() as f64
}

/// Plan §6 v2.3 king saturation: share of (position, side) pairs with
/// `breakdown/d_max > 2` (tanh saturated) or `z < -5` (dead).
#[derive(Clone, Copy, Debug)]
pub struct KingSatV23 {
    pub saturated_share: f64,
    pub dead_share: f64,
    pub share: f64,
    pub n_pairs: usize,
    pub n_saturated: usize,
    pub n_dead: usize,
    pub n_counted: usize,
}

pub fn king_sat_share_v23(samples: &[Sample], params: &Params) -> KingSatV23 {
    let mut n_pairs = 0usize;
    let mut n_sat = 0usize;
    let mut n_dead = 0usize;
    let mut n_counted = 0usize;
    for s in samples {
        let diags = king_diagnostics(&s.pos, params, &EVAL_L1);
        for d in diags.into_iter().flatten() {
            n_pairs += 1;
            let saturated = d.breakdown / d.d_max > 2.0;
            let dead = d.z < -5.0;
            if saturated {
                n_sat += 1;
            }
            if dead {
                n_dead += 1;
            }
            if saturated || dead {
                n_counted += 1;
            }
        }
    }
    let denom = n_pairs.max(1) as f64;
    KingSatV23 {
        saturated_share: n_sat as f64 / denom,
        dead_share: n_dead as f64 / denom,
        share: n_counted as f64 / denom,
        n_pairs,
        n_saturated: n_sat,
        n_dead,
        n_counted,
    }
}

/// Per-position indicators (0/1) for territory saturation share bootstrap.
fn terr_sat_indicators(samples: &[Sample], params: &Params) -> Vec<f64> {
    samples
        .iter()
        .map(|s| {
            let fields = transport::compute(s.pos.board(), params);
            let mut sat = 0usize;
            for sq in Square::ALL {
                let dphi =
                    (fields.influence(Color::White, sq) - fields.influence(Color::Black, sq)).abs()
                        / PHI_0;
                if dphi > 2.0 {
                    sat += 1;
                }
            }
            sat as f64 / 64.0
        })
        .collect()
}

/// Per-position king v2.3 share (averaged over sides present).
fn king_sat_v23_indicators(samples: &[Sample], params: &Params) -> Vec<f64> {
    samples
        .iter()
        .map(|s| {
            let diags = king_diagnostics(&s.pos, params, &EVAL_L1);
            let mut n = 0usize;
            let mut c = 0usize;
            for d in diags.into_iter().flatten() {
                n += 1;
                if d.breakdown / d.d_max > 2.0 || d.z < -5.0 {
                    c += 1;
                }
            }
            if n == 0 { 0.0 } else { c as f64 / n as f64 }
        })
        .collect()
}

fn edge_report(params: &Params) -> Value {
    let mut near_edge = Vec::new();
    let mut on_floor = Vec::new();
    let mut soft_flags = Vec::new();
    let headline_names = [
        "chi",
        "alpha_p",
        "alpha_n",
        "alpha_b",
        "alpha_r",
        "alpha_q",
        "alpha_k",
        "lambda",
        "w_0",
        "w_c",
        "g_0",
        "x_0",
        "xi",
        "omega_chk",
    ];
    for name in table::tuned() {
        let Some(v) = params.get(name) else {
            continue;
        };
        let Some((lo, hi)) = Params::range(name) else {
            continue;
        };
        let width = (hi - lo).max(1e-6);
        let tol = 0.01 * width;
        if (v - lo).abs() <= tol || (v - hi).abs() <= tol {
            near_edge.push(json!({ "name": name, "value": v, "lo": lo, "hi": hi }));
        }
        if let Some(floor) = table::floor(name)
            && (v - floor).abs() <= 1e-6
        {
            on_floor.push(json!({ "name": name, "value": v, "floor": floor }));
        }
    }
    let x0 = params.x_0;
    let xi = params.xi;
    let lambda = params.lambda;
    if x0 > 6.0 {
        soft_flags.push(json!({ "name": "x_0", "value": x0, "flag": "x_0 > 6" }));
    }
    if xi > 2.0 {
        soft_flags.push(json!({ "name": "xi", "value": xi, "flag": "xi > 2" }));
    }
    if lambda > 0.35 {
        soft_flags.push(json!({ "name": "lambda", "value": lambda, "flag": "lambda > 0.35" }));
    }
    let headline: Vec<Value> = headline_names
        .iter()
        .filter_map(|&n| {
            let v = params.get(n)?;
            let (lo, hi) = Params::range(n)?;
            let width = (hi - lo).max(1e-6);
            let tol = 0.01 * width;
            let edge = (v - lo).abs() <= tol || (v - hi).abs() <= tol;
            let floor_hit = table::floor(n).is_some_and(|f| (v - f).abs() <= 1e-6);
            if edge || floor_hit {
                Some(json!({
                    "name": n,
                    "value": v,
                    "near_edge": edge,
                    "on_floor": floor_hit,
                }))
            } else {
                None
            }
        })
        .collect();
    json!({
        "near_edge": near_edge,
        "on_floor": on_floor,
        "headline": headline,
        "soft_flags": soft_flags,
    })
}

fn loss_readout_json(
    name: &str,
    ci_v01: Ci,
    ci_m: Ci,
    ratio: Option<Ci>,
    trip_delta: bool,
    report_only_delta: bool,
) -> Value {
    json!({
        "name": name,
        "delta_v01": ci_v01.to_json(),
        "delta_m": ci_m.to_json(),
        "ratio": ratio.map(|r| r.to_json()),
        "trip_delta": trip_delta,
        "report_only_delta": report_only_delta,
        "report_only_reason": if report_only_delta {
            Some("no measurable baseline contribution (Δloss_v01 CI includes 0)")
        } else {
            None
        },
    })
}

fn flip_json(level: &str, f: &FlipCounts) -> Value {
    json!({
        "level": level,
        "flip_v01": f.n_flip_v01,
        "flip_m": f.n_flip_m,
        "n01": f.n01,
        "n10": f.n10,
        "mcnemar_p": f.p,
        "trip": f.trip,
        "report_only": f.report_only,
    })
}

/// Run collapse-guard for one fitted model `M` against v0.1.
///
/// - `chi0_fit1`: χ=0 refit of the shipped fit; used for T-c when `model_id == "fit1"`.
/// - For `fit2`, χ is zeroed (no refit) and T-c is report-only.
#[allow(clippy::too_many_arguments)]
pub fn run_collapse_guard(
    train: &[Sample],
    val: &[Sample],
    suite: &[Sample],
    v01: &Params,
    k_v01: f64,
    model: &Params,
    k_model: f64,
    chi0_fit1: Option<&Params>,
    model_id: &str,
) -> CollapseReport {
    let clusters = game_clusters(val);

    // --- (a) king-Φ, (b) terr Δloss ---
    let base_v = sqerrs_with_config(val, v01, k_v01, &cfg_base());
    let king_v = sqerrs_with_config(val, v01, k_v01, &cfg_king_phi_off());
    let terr_v = sqerrs_with_config(val, v01, k_v01, &cfg_terr_off());
    let base_m = sqerrs_with_config(val, model, k_model, &cfg_base());
    let king_m = sqerrs_with_config(val, model, k_model, &cfg_king_phi_off());
    let terr_m = sqerrs_with_config(val, model, k_model, &cfg_terr_off());

    let d_king_v = per_pos_delta(&king_v, &base_v);
    let d_king_m = per_pos_delta(&king_m, &base_m);
    let d_terr_v = per_pos_delta(&terr_v, &base_v);
    let d_terr_m = per_pos_delta(&terr_m, &base_m);

    let (ci_king_v, ci_king_m, ratio_king) =
        bootstrap_delta_and_ratio(&d_king_v, &d_king_m, &clusters, N_BOOT, BOOT_SEED);
    let report_only_king = ci_king_v.includes_zero();
    let trip_king_delta = match ratio_king {
        Some(r) if !report_only_king => r.hi < 0.5,
        _ => false,
    };

    let (ci_terr_v, ci_terr_m, ratio_terr) =
        bootstrap_delta_and_ratio(&d_terr_v, &d_terr_m, &clusters, N_BOOT, BOOT_SEED);
    let report_only_terr = ci_terr_v.includes_zero();
    let trip_terr_delta = match ratio_terr {
        Some(r) if !report_only_terr => r.hi < 0.5,
        _ => false,
    };

    // --- flips ---
    let flip_king_l1 = flip_test(suite, v01, model, Level::Quiescent, cfg_king_phi_off);
    let flip_king_l2 = flip_test(suite, v01, model, Level::Reply, cfg_king_phi_off);
    let flip_terr_l1 = flip_test(suite, v01, model, Level::Quiescent, cfg_terr_off);
    let flip_terr_l2 = flip_test(suite, v01, model, Level::Reply, cfg_terr_off);

    let trip_a = trip_king_delta || flip_king_l1.trip || flip_king_l2.trip;
    let trip_b = trip_terr_delta || flip_terr_l1.trip || flip_terr_l2.trip;

    // --- (c) χ ---
    // Plan §6: Δloss_c(M) = val_loss(χ=0 refit of M) − val_loss(M), with k
    // refit for the χ=0 model (same as v0.1). Before pin23, fit1 used k_model
    // for the χ=0 params (triggers.rs ~579); that is fixed here.
    let mut p_chi0_v = v01.clone();
    p_chi0_v.set("chi", 0.0);
    let k_chi0_v = if train.is_empty() {
        k_v01
    } else {
        fit_scale(train, &p_chi0_v)
    };
    let chi0_v_errs = sqerrs_with_config(val, &p_chi0_v, k_chi0_v, &cfg_base());
    let d_chi_v = per_pos_delta(&chi0_v_errs, &base_v);
    let ci_chi_v = bootstrap_delta_ci(&d_chi_v, &clusters, N_BOOT, BOOT_SEED);

    let (ci_chi_m, trip_c, chi_mode, k_chi0_m) = if model_id == "fit1" {
        let chi0 = chi0_fit1.expect("fit1 requires chi0_fit1 params");
        let k_chi0_m = if train.is_empty() {
            k_model
        } else {
            fit_scale(train, chi0)
        };
        let chi0_errs = sqerrs_with_config(val, chi0, k_chi0_m, &cfg_base());
        let d_chi_m = per_pos_delta(&chi0_errs, &base_m);
        let ci_chi_m = bootstrap_delta_ci(&d_chi_m, &clusters, N_BOOT, BOOT_SEED);
        let trip = ci_chi_v.excludes_zero() && ci_chi_m.includes_zero();
        (ci_chi_m, trip, "chi0_refit", k_chi0_m)
    } else {
        // fit2 diagnostic: zeroed χ with k refit, report-only.
        let mut p0 = model.clone();
        p0.set("chi", 0.0);
        let k_chi0_m = if train.is_empty() {
            k_model
        } else {
            fit_scale(train, &p0)
        };
        let zero_errs = sqerrs_with_config(val, &p0, k_chi0_m, &cfg_base());
        let d = per_pos_delta(&zero_errs, &base_m);
        let ci = bootstrap_delta_ci(&d, &clusters, N_BOOT, BOOT_SEED);
        (ci, false, "zeroed_report_only", k_chi0_m)
    };
    let report_only_c = ci_chi_v.includes_zero() || model_id != "fit1";

    // --- T-sat (plan §6 v2.3) ---
    let terr_sat_v = terr_sat_share(val, v01);
    let terr_sat_m = terr_sat_share(val, model);
    let king_v23_v = king_sat_share_v23(val, v01);
    let king_v23_m = king_sat_share_v23(val, model);
    let king_proxy_v = king_sat_share_proxy(val, v01);
    let king_proxy_m = king_sat_share_proxy(val, model);
    let trip_sat = (terr_sat_m - terr_sat_v) > 0.10 || (king_v23_m.share - king_v23_v.share) > 0.10;

    let terr_ind_v = terr_sat_indicators(val, v01);
    let terr_ind_m = terr_sat_indicators(val, model);
    let king_ind_v = king_sat_v23_indicators(val, v01);
    let king_ind_m = king_sat_v23_indicators(val, model);
    let ci_terr_sat_v = bootstrap_mean_ci(&terr_ind_v, &clusters, N_BOOT, BOOT_SEED);
    let ci_terr_sat_m = bootstrap_mean_ci(&terr_ind_m, &clusters, N_BOOT, BOOT_SEED);
    let ci_king_sat_v = bootstrap_mean_ci(&king_ind_v, &clusters, N_BOOT, BOOT_SEED);
    let ci_king_sat_m = bootstrap_mean_ci(&king_ind_m, &clusters, N_BOOT, BOOT_SEED);

    // Material-ordering margins |n−b| mg/eg (point values; no per-position
    // sample, so bootstrap CI is not applicable — report point only).
    let mat_margin_mg = (model.m_n_mg - model.m_b_mg).abs();
    let mat_margin_eg = (model.m_n_eg - model.m_b_eg).abs();

    // --- T-edge (report only) ---
    let edges = edge_report(model);

    let tripped = trip_a || trip_b || trip_c || trip_sat;

    let report = json!({
        "model_id": model_id,
        "tripped": tripped,
        "mse_val": {
            "v01": mse(val, v01, k_v01),
            "m": mse(val, model, k_model),
            "v01_king_phi_off": mse_with_config(val, v01, k_v01, &cfg_king_phi_off()),
            "m_king_phi_off": mse_with_config(val, model, k_model, &cfg_king_phi_off()),
            "v01_terr_off": mse_with_config(val, v01, k_v01, &cfg_terr_off()),
            "m_terr_off": mse_with_config(val, model, k_model, &cfg_terr_off()),
        },
        "T_a_king_phi": {
            "delta_loss": loss_readout_json(
                "king_phi",
                ci_king_v,
                ci_king_m,
                ratio_king,
                trip_king_delta,
                report_only_king,
            ),
            "flips_L1": flip_json("Quiescent", &flip_king_l1),
            "flips_L2": flip_json("Reply", &flip_king_l2),
            "trip": trip_a,
        },
        "T_b_terr": {
            "delta_loss": loss_readout_json(
                "terr",
                ci_terr_v,
                ci_terr_m,
                ratio_terr,
                trip_terr_delta,
                report_only_terr,
            ),
            "flips_L1": flip_json("Quiescent", &flip_terr_l1),
            "flips_L2": flip_json("Reply", &flip_terr_l2),
            "trip": trip_b,
        },
        "T_c_chi": {
            "mode": chi_mode,
            "delta_v01": ci_chi_v.to_json(),
            "delta_m": ci_chi_m.to_json(),
            "k_chi0_v01": k_chi0_v,
            "k_chi0_m": k_chi0_m,
            "k_model": k_model,
            "definition": "Δloss_c = val_loss(χ=0, k_refit) − val_loss(M); k refit on train",
            "trip": trip_c,
            "report_only": report_only_c,
            "note": if report_only_c && ci_chi_v.includes_zero() {
                "conditional on frozen θ_*; Δloss_c(v0.1) CI includes 0"
            } else if model_id != "fit1" {
                "fit2 uses zeroed χ with k refit (report-only)"
            } else {
                ""
            },
        },
        "T_sat": {
            "definition": "plan §6 v2.3",
            "terr_share_v01": terr_sat_v,
            "terr_share_m": terr_sat_m,
            "terr_share_v01_ci": ci_terr_sat_v.to_json(),
            "terr_share_m_ci": ci_terr_sat_m.to_json(),
            "king_sat_saturated_share_v01": king_v23_v.saturated_share,
            "king_sat_saturated_share_m": king_v23_m.saturated_share,
            "king_dead_share_v01": king_v23_v.dead_share,
            "king_dead_share_m": king_v23_m.dead_share,
            "king_share_v23_v01": king_v23_v.share,
            "king_share_v23_m": king_v23_m.share,
            "king_share_v23_v01_ci": ci_king_sat_v.to_json(),
            "king_share_v23_m_ci": ci_king_sat_m.to_json(),
            "n_pairs_v01": king_v23_v.n_pairs,
            "n_pairs_m": king_v23_m.n_pairs,
            "king_proxy_share_v01": king_proxy_v,
            "king_proxy_share_m": king_proxy_m,
            "king_proxy": "rel_change(king, d_max vs 2*d_max) < 1%",
            "information_only": true,
            "trip": trip_sat,
        },
        "material_margins": {
            "abs_n_minus_b_mg": mat_margin_mg,
            "abs_n_minus_b_eg": mat_margin_eg,
            "bootstrap_ci": "not_applicable",
            "reason": "margins are functions of the parameter vector, not per-position samples",
        },
        "T_edge": edges,
        "suite_n": suite.len(),
        "val_n": val.len(),
        "n_boot": N_BOOT,
    });

    CollapseReport { report, tripped }
}

/// Pretty-print the F1 (or F2) trigger table to stdout.
pub fn print_trigger_table(report: &CollapseReport) {
    let r = &report.report;
    let id = r["model_id"].as_str().unwrap_or("?");
    println!("=== collapse-guard trigger table ({id}) ===");
    println!(
        "T-a king_phi: trip={}  Δloss_report_only={}  flips_L1_trip={}  flips_L2_trip={}",
        r["T_a_king_phi"]["trip"],
        r["T_a_king_phi"]["delta_loss"]["report_only_delta"],
        r["T_a_king_phi"]["flips_L1"]["trip"],
        r["T_a_king_phi"]["flips_L2"]["trip"],
    );
    println!(
        "T-b terr:     trip={}  Δloss_report_only={}  flips_L1_trip={}  flips_L2_trip={}",
        r["T_b_terr"]["trip"],
        r["T_b_terr"]["delta_loss"]["report_only_delta"],
        r["T_b_terr"]["flips_L1"]["trip"],
        r["T_b_terr"]["flips_L2"]["trip"],
    );
    println!(
        "T-c chi:      trip={}  report_only={}  mode={}",
        r["T_c_chi"]["trip"], r["T_c_chi"]["report_only"], r["T_c_chi"]["mode"]
    );
    println!(
        "T-sat:        trip={}  terr {:.4}->{:.4}  king_v23 {:.4}->{:.4}  (proxy info-only {:.4}->{:.4})",
        r["T_sat"]["trip"],
        r["T_sat"]["terr_share_v01"].as_f64().unwrap_or(0.0),
        r["T_sat"]["terr_share_m"].as_f64().unwrap_or(0.0),
        r["T_sat"]["king_share_v23_v01"].as_f64().unwrap_or(0.0),
        r["T_sat"]["king_share_v23_m"].as_f64().unwrap_or(0.0),
        r["T_sat"]["king_proxy_share_v01"].as_f64().unwrap_or(0.0),
        r["T_sat"]["king_proxy_share_m"].as_f64().unwrap_or(0.0),
    );
    let headline = r["T_edge"]["headline"]
        .as_array()
        .map(|a| a.len())
        .unwrap_or(0);
    println!("T-edge:       headline_hits={headline} (report-only, does not STOP_SHIP)");
    println!("tripped={}", report.tripped);
}

/// Material ordering (§4): 1 < m_n, m_b < m_r < m_q and |m_n−m_b| ≤ 0.5 (mg and eg).
pub fn material_ordering_ok(p: &Params) -> bool {
    fn side(n: f32, b: f32, r: f32, q: f32) -> bool {
        n > 1.0 && b > 1.0 && n < r && b < r && r < q && (n - b).abs() <= 0.5
    }
    side(p.m_n_mg, p.m_b_mg, p.m_r_mg, p.m_q_mg) && side(p.m_n_eg, p.m_b_eg, p.m_r_eg, p.m_q_eg)
}

/// Round active knobs onto a 1e-3 grid, then re-apply floors/ranges.
pub fn round_params(params: &Params, active: &[&str]) -> Params {
    let mut out = params.clone();
    for &name in active {
        let v = out.get(name).unwrap_or(0.0);
        let rounded = (f64::from(v) * 1000.0).round() / 1000.0;
        out.set(name, rounded as f32);
    }
    crate::loss::project(&mut out, active, true);
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bootstrap_ci_contains_point_estimate() {
        // Tiny synthetic: three clusters with distinct means.
        let values = vec![1.0, 1.0, 2.0, 2.0, 3.0];
        let clusters = vec![vec![0, 1], vec![2, 3], vec![4]];
        let ci = bootstrap_mean_ci(&values, &clusters, 500, 42);
        let point = values.iter().sum::<f64>() / values.len() as f64;
        assert!(
            (ci.mean - point).abs() < 1e-12,
            "mean should be the point estimate"
        );
        assert!(
            ci.lo <= point + 1e-9 && point - 1e-9 <= ci.hi,
            "95% CI [{}, {}] must contain point {}",
            ci.lo,
            ci.hi,
            point
        );
    }

    #[test]
    fn mcnemar_one_sided_decreases_when_m_wins() {
        // More flips only under v0.1 than under M → small one-sided p.
        let p = mcnemar_one_sided(20, 2);
        assert!(p < 0.01, "p={p}");
        // Equal discordant counts: CDF through the median is > 0.5.
        let p_eq = mcnemar_one_sided(5, 5);
        assert!(p_eq > 0.5 && p_eq < 0.7, "p_eq={p_eq}");
    }
}
