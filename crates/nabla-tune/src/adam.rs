//! Adam with range-scaled steps and projected updates.

use nabla_core::Params;

use crate::grad::gradient;
use crate::loss::{Sample, mse, mse_with_prior, project};

pub const MAX_ITERS: usize = 300;
pub const PATIENCE: usize = 20;
pub const ADAM_LR: f64 = 5e-3;
pub const ADAM_B1: f64 = 0.9;
pub const ADAM_B2: f64 = 0.999;
pub const ADAM_EPS: f64 = 1e-8;

#[derive(Clone, Debug)]
pub struct TracePoint {
    pub iter: usize,
    pub train_mse: f64,
    pub val_mse: f64,
}

pub struct AdamResult {
    pub params: Params,
    pub trace: Vec<TracePoint>,
    pub best_val: f64,
}

/// Adam on `active` knobs. Early-stops on raw validation MSE (no prior).
#[allow(clippy::too_many_arguments)]
pub fn fit(
    train: &[Sample],
    val: &[Sample],
    grad_samples: &[Sample],
    defaults: &Params,
    k: f64,
    active: &[&str],
    analytic_set: &[&str],
    rho: f64,
    max_iters: usize,
    apply_floors: bool,
) -> AdamResult {
    let mut params = defaults.clone();
    project(&mut params, active, apply_floors);
    let mut m = vec![0.0f64; active.len()];
    let mut v = vec![0.0f64; active.len()];
    let mut best = params.clone();
    let mut best_val = mse(val, &params, k);
    let mut stale = 0usize;
    let mut trace = Vec::new();

    let max_iters = max_iters.min(MAX_ITERS);
    for t in 1..=max_iters {
        let g = gradient(
            grad_samples,
            &params,
            k,
            defaults,
            rho,
            active,
            analytic_set,
        );
        let bc1 = 1.0 - libm::pow(ADAM_B1, t as f64);
        let bc2 = 1.0 - libm::pow(ADAM_B2, t as f64);
        for i in 0..active.len() {
            m[i] = ADAM_B1 * m[i] + (1.0 - ADAM_B1) * g[i];
            v[i] = ADAM_B2 * v[i] + (1.0 - ADAM_B2) * g[i] * g[i];
            let mhat = m[i] / bc1;
            let vhat = v[i] / bc2;
            let width = f64::from(crate::table::range_width(active[i]));
            let step = ADAM_LR * width * mhat / (vhat.sqrt() + ADAM_EPS);
            let cur = f64::from(params.get(active[i]).unwrap_or(0.0));
            params.set(active[i], (cur - step) as f32);
        }
        project(&mut params, active, apply_floors);

        let tr = mse(train, &params, k);
        let va = mse(val, &params, k);
        let _ = mse_with_prior(val, &params, k, defaults, rho, active);
        trace.push(TracePoint {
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
    AdamResult {
        params: best,
        trace,
        best_val,
    }
}

pub const POLISH_MAX_ITERS: usize = 50;
pub const POLISH_STALE: usize = 3;

#[derive(Clone, Debug)]
pub struct PolishTrace {
    pub iter: usize,
    pub g_norm: f64,
    pub wall_s: f64,
}

pub struct PolishResult {
    pub params: Params,
    pub trace: Vec<PolishTrace>,
    pub best_iter: usize,
    pub g_norm_start: f64,
    pub g_norm_best: f64,
    pub stop_reason: &'static str,
}

fn g_norm_range_scaled(g_raw: &[f64], active: &[&str]) -> f64 {
    let mut s = 0.0f64;
    for (i, &name) in active.iter().enumerate() {
        let w = f64::from(crate::table::range_width(name));
        let grs = g_raw[i] * w;
        s += grs * grs;
    }
    s.sqrt()
}

/// Full-N polish: same Adam settings, gradient over all train rows, stop when
/// ‖g_full‖_rs has not set a new minimum for 3 consecutive iterations (or 50).
#[allow(clippy::too_many_arguments)]
pub fn polish(
    train: &[Sample],
    defaults: &Params,
    init: &Params,
    k: f64,
    active: &[&str],
    analytic_set: &[&str],
    rho: f64,
    apply_floors: bool,
) -> PolishResult {
    let mut params = init.clone();
    project(&mut params, active, apply_floors);
    let mut m = vec![0.0f64; active.len()];
    let mut v = vec![0.0f64; active.len()];

    let g0 = gradient(train, &params, k, defaults, rho, active, analytic_set);
    let g_norm_start = g_norm_range_scaled(&g0, active);
    let mut best = params.clone();
    let mut g_norm_best = g_norm_start;
    let mut best_iter = 0usize;
    let mut stale = 0usize;
    let mut trace = vec![PolishTrace {
        iter: 0,
        g_norm: g_norm_start,
        wall_s: 0.0,
    }];
    let mut stop_reason = "max_iters";

    for t in 1..=POLISH_MAX_ITERS {
        let t0 = std::time::Instant::now();
        let g = gradient(train, &params, k, defaults, rho, active, analytic_set);
        let gn = g_norm_range_scaled(&g, active);
        let wall_s = t0.elapsed().as_secs_f64();
        trace.push(PolishTrace {
            iter: t,
            g_norm: gn,
            wall_s,
        });
        println!("  polish {t:2}: ‖g‖_rs={gn:.8e} wall={wall_s:.2}s");

        if gn + 1e-18 < g_norm_best {
            g_norm_best = gn;
            best = params.clone();
            best_iter = t;
            stale = 0;
        } else {
            stale += 1;
            if stale >= POLISH_STALE {
                stop_reason = "stale_g_norm";
                // Still apply this step's params? Spec: return iterate with
                // smallest ‖g‖ — that is `best`, measured before/at this g.
                break;
            }
        }

        let bc1 = 1.0 - libm::pow(ADAM_B1, t as f64);
        let bc2 = 1.0 - libm::pow(ADAM_B2, t as f64);
        for i in 0..active.len() {
            m[i] = ADAM_B1 * m[i] + (1.0 - ADAM_B1) * g[i];
            v[i] = ADAM_B2 * v[i] + (1.0 - ADAM_B2) * g[i] * g[i];
            let mhat = m[i] / bc1;
            let vhat = v[i] / bc2;
            let width = f64::from(crate::table::range_width(active[i]));
            let step = ADAM_LR * width * mhat / (vhat.sqrt() + ADAM_EPS);
            let cur = f64::from(params.get(active[i]).unwrap_or(0.0));
            params.set(active[i], (cur - step) as f32);
        }
        project(&mut params, active, apply_floors);
    }

    // Re-evaluate best's g_norm if best_iter==0 we already have it.
    PolishResult {
        params: best,
        trace,
        best_iter,
        g_norm_start,
        g_norm_best,
        stop_reason,
    }
}
