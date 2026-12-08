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
