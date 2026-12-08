//! Mixed analytic / finite-difference gradient of the Brier loss.

use nabla_core::transport;
use nabla_core::{Params, evaluate, evaluate_with_fields};
use rayon::prelude::*;
use shakmaty::Position;

use crate::features::linear_feature;
use crate::loss::{EVAL_L1, Sample, mse_serial, project};
use crate::table::{self, GradKind};

/// FD step as a fraction of each coefficient's range width.
pub const FD_FRAC: f32 = 1e-2;

fn logistic_parts(k: f64, e: f64) -> (f64, f64) {
    let sigma = 1.0 / (1.0 + libm::exp(-k * e));
    let sigma_prime = sigma * (1.0 - sigma);
    (sigma, sigma_prime)
}

fn prior_grad_component(params: &Params, prior0: &Params, rho: f64, name: &str) -> f64 {
    if rho == 0.0 {
        return 0.0;
    }
    let w = f64::from(params.get(name).unwrap_or(0.0));
    let w0 = f64::from(prior0.get(name).unwrap_or(0.0));
    let rw = f64::from(table::range_width(name));
    2.0 * rho * (w - w0) / (rw * rw)
}

/// Gradient of mean Brier loss (+ optional prior) w.r.t. `active` knobs.
///
/// Analytic knobs use $\sum 2(\sigma-r)\sigma' k \cdot \mathrm{feature}$;
/// FD knobs use central differences with step `FD_FRAC * range_width`.
pub fn gradient(
    samples: &[Sample],
    params: &Params,
    k: f64,
    prior0: &Params,
    rho: f64,
    active: &[&str],
    analytic_set: &[&str],
) -> Vec<f64> {
    let n = samples.len().max(1) as f64;
    let mut g = vec![0.0f64; active.len()];

    // Analytic accumulation (parallel over samples, reduce in index order).
    let a_idx: Vec<(usize, &str)> = active
        .iter()
        .enumerate()
        .filter_map(|(i, &name)| {
            if analytic_set.contains(&name) {
                Some((i, name))
            } else {
                None
            }
        })
        .collect();

    if !a_idx.is_empty() {
        let chunk = crate::loss::CHUNK;
        let n_chunks = samples.len().div_ceil(chunk);
        let mut partials = vec![vec![0.0f64; a_idx.len()]; n_chunks];
        partials.par_iter_mut().enumerate().for_each(|(ci, slot)| {
            let start = ci * chunk;
            let end = (start + chunk).min(samples.len());
            for sample in &samples[start..end] {
                let fields = transport::compute(sample.pos.board(), params);
                let e =
                    f64::from(evaluate_with_fields(&sample.pos, params, &EVAL_L1, &fields).total());
                let (sigma, sp) = logistic_parts(k, e);
                let common = 2.0 * (sigma - f64::from(sample.result)) * sp * k;
                for (j, &(_, name)) in a_idx.iter().enumerate() {
                    let feat = f64::from(linear_feature(&sample.pos, params, name, &fields));
                    slot[j] += common * feat;
                }
            }
        });
        for slot in &partials {
            for (j, &(i, _)) in a_idx.iter().enumerate() {
                g[i] += slot[j];
            }
        }
        for &(i, _) in &a_idx {
            g[i] /= n;
        }
    }

    // FD knobs: parallel over parameters.
    let fd_idx: Vec<(usize, &str)> = active
        .iter()
        .enumerate()
        .filter_map(|(i, &name)| {
            if analytic_set.contains(&name) {
                None
            } else {
                Some((i, name))
            }
        })
        .collect();

    let fd_vals: Vec<(usize, f64)> = fd_idx
        .par_iter()
        .map(|&(i, name)| {
            let width = table::range_width(name);
            let h = (FD_FRAC * width).max(1e-5);
            let base = params.get(name).unwrap_or(0.0);
            let mut plus = params.clone();
            let mut minus = params.clone();
            plus.set(name, base + h);
            minus.set(name, base - h);
            project(&mut plus, &[name], true);
            project(&mut minus, &[name], true);
            let bp = plus.get(name).unwrap_or(base);
            let bm = minus.get(name).unwrap_or(base);
            let denom = f64::from((bp - bm).max(1e-8));
            let fp = mse_serial(samples, &plus, k) + prior_grad_loss(&plus, prior0, rho, active);
            let fm = mse_serial(samples, &minus, k) + prior_grad_loss(&minus, prior0, rho, active);
            (i, (fp - fm) / denom)
        })
        .collect();
    for (i, v) in fd_vals {
        g[i] = v;
    }

    // Analytic prior (FD path already folded prior into mse difference).
    for &(i, name) in &a_idx {
        g[i] += prior_grad_component(params, prior0, rho, name);
    }

    g
}

fn prior_grad_loss(params: &Params, prior0: &Params, rho: f64, active: &[&str]) -> f64 {
    if rho == 0.0 {
        return 0.0;
    }
    let mut pen = 0.0f64;
    for &name in active {
        let w = f64::from(params.get(name).unwrap_or(0.0));
        let w0 = f64::from(prior0.get(name).unwrap_or(0.0));
        let rw = f64::from(table::range_width(name));
        let z = (w - w0) / rw;
        pen += z * z;
    }
    rho * pen
}

/// Pure FD gradient for every active name (used by the gradient gate).
pub fn central_grad_all(
    samples: &[Sample],
    params: &Params,
    k: f64,
    active: &[&str],
    fd_frac: f32,
) -> Vec<f64> {
    active
        .par_iter()
        .map(|&name| {
            let width = table::range_width(name);
            let h = (fd_frac * width).max(1e-5);
            let base = params.get(name).unwrap_or(0.0);
            let mut plus = params.clone();
            let mut minus = params.clone();
            plus.set(name, base + h);
            minus.set(name, base - h);
            project(&mut plus, &[name], true);
            project(&mut minus, &[name], true);
            let bp = plus.get(name).unwrap_or(base);
            let bm = minus.get(name).unwrap_or(base);
            let denom = f64::from((bp - bm).max(1e-8));
            let fp = mse_serial(samples, &plus, k);
            let fm = mse_serial(samples, &minus, k);
            (fp - fm) / denom
        })
        .collect()
}

/// Gate analytic knobs against FD at v0.1. Returns the analytic set after
/// demoting any A→FD failures (relative error > 1e-3 at the finer/Richardson check).
pub fn gradient_gate(
    samples: &[Sample],
    params: &Params,
    k: f64,
    mut analytic_names: Vec<&'static str>,
) -> Vec<&'static str> {
    if samples.is_empty() || analytic_names.is_empty() {
        return analytic_names;
    }
    let active = analytic_names.clone();
    let g_a = gradient(samples, params, k, params, 0.0, &active, &analytic_names);
    let g_fd_coarse = central_grad_all(samples, params, k, &active, FD_FRAC);
    let g_fd_fine = central_grad_all(samples, params, k, &active, FD_FRAC * 0.5);

    let norm = g_a.iter().map(|x| x * x).sum::<f64>().sqrt().max(1e-12);

    let mut demoted = Vec::new();
    let mut keep = Vec::new();
    for (i, &name) in active.iter().enumerate() {
        // Richardson: (4*fine - coarse) / 3
        let rich = (4.0 * g_fd_fine[i] - g_fd_coarse[i]) / 3.0;
        let err_fine = (g_a[i] - g_fd_fine[i]).abs() / norm;
        let err_rich = (g_a[i] - rich).abs() / norm;
        let err = err_fine.min(err_rich);
        if err > 1e-3 {
            demoted.push((name, err));
        } else {
            keep.push(name);
        }
    }
    if !demoted.is_empty() {
        println!(
            "gradient_gate: demoting {} A→FD knob(s): {:?}",
            demoted.len(),
            demoted
                .iter()
                .map(|(n, e)| format!("{n}:{e:.3e}"))
                .collect::<Vec<_>>()
        );
    } else {
        println!(
            "gradient_gate: all {} analytic knobs agree with FD (rel ≤ 1e-3)",
            keep.len()
        );
    }
    analytic_names = keep;
    analytic_names
}

/// Lookup whether `name` is currently treated as analytic.
pub fn is_analytic(name: &str, analytic_set: &[&str]) -> bool {
    analytic_set.contains(&name)
}

/// Grad kind after gating (table default, possibly demoted).
pub fn effective_grad(name: &str, analytic_set: &[&str]) -> GradKind {
    if analytic_set.contains(&name) {
        GradKind::Analytic
    } else if table::finite_diff().contains(&name) || table::analytic().contains(&name) {
        GradKind::FiniteDiff
    } else {
        GradKind::None
    }
}

/// Convenience: energy at defaults (used by smoke checks).
pub fn energy_total(samples: &[Sample], params: &Params) -> f64 {
    samples
        .iter()
        .map(|s| f64::from(evaluate(&s.pos, params, &EVAL_L1).total()))
        .sum()
}
