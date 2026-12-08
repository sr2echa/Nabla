//! Deterministic Texel MSE (Brier) and logistic scale fit.

use nabla_core::{EvalConfig, Params, evaluate};
use rayon::prelude::*;
use shakmaty::Chess;

use crate::knobs;

pub const EVAL_L1: EvalConfig = EvalConfig {
    realisable_capture: false,
    disabled: 0,
};

pub const CHUNK: usize = 1024;

pub struct Sample {
    pub pos: Chess,
    pub result: f32,
}

/// Ordered parallel reduction: each chunk is summed independently, then chunks
/// are added in increasing index order so a rerun is bit-identical.
pub fn mse(samples: &[Sample], params: &Params, k: f32) -> f32 {
    if samples.is_empty() {
        return 0.0;
    }
    let n_chunks = samples.len().div_ceil(CHUNK);
    let mut partial = vec![0.0f64; n_chunks];
    partial.par_iter_mut().enumerate().for_each(|(i, slot)| {
        let start = i * CHUNK;
        let end = (start + CHUNK).min(samples.len());
        let mut sum = 0.0f64;
        for sample in &samples[start..end] {
            let e = evaluate(&sample.pos, params, &EVAL_L1).total();
            let pred = 1.0 / (1.0 + libm::expf(-k * e));
            let err = f64::from(sample.result) - f64::from(pred);
            sum += err * err;
        }
        *slot = sum;
    });
    let total: f64 = partial.iter().sum();
    (total / samples.len() as f64) as f32
}

pub fn mse_with_prior(samples: &[Sample], params: &Params, k: f32, prior0: &Params, rho: f32) -> f32 {
    let data = mse(samples, params, k);
    if rho == 0.0 {
        return data;
    }
    let mut pen = 0.0f64;
    for &name in knobs::CANDIDATE {
        let w = f64::from(params.get(name).unwrap_or(0.0));
        let w0 = f64::from(prior0.get(name).unwrap_or(0.0));
        let rw = f64::from(knobs::range_width(name));
        let z = (w - w0) / rw;
        pen += z * z;
    }
    data + rho * pen as f32
}

/// Golden-section search on `k ∈ [0.05, 2.0]` minimising MSE on `samples`.
pub fn fit_scale(samples: &[Sample], params: &Params) -> f32 {
    let evals: Vec<(f32, f32)> = samples
        .iter()
        .map(|s| (evaluate(&s.pos, params, &EVAL_L1).total(), s.result))
        .collect();
    let score = |k: f32| -> f32 {
        let mut sum = 0.0f64;
        for &(e, r) in &evals {
            let pred = 1.0 / (1.0 + libm::expf(-k * e));
            let err = f64::from(r) - f64::from(pred);
            sum += err * err;
        }
        (sum / evals.len() as f64) as f32
    };

    let phi = 0.618_034_f32;
    let mut a = 0.05_f32;
    let mut b = 2.0_f32;
    let mut c = b - phi * (b - a);
    let mut d = a + phi * (b - a);
    let mut fc = score(c);
    let mut fd = score(d);
    for _ in 0..60 {
        if fc < fd {
            b = d;
            d = c;
            fd = fc;
            c = b - phi * (b - a);
            fc = score(c);
        } else {
            a = c;
            c = d;
            fc = fd;
            d = a + phi * (b - a);
            fd = score(d);
        }
    }
    0.5 * (a + b)
}

pub fn project(params: &mut Params, active: &[&str]) {
    for &name in active {
        let Some((lo, hi)) = Params::range(name) else {
            continue;
        };
        let mut v = params.get(name).unwrap_or(0.0).clamp(lo, hi);
        if let Some(floor) = knobs::hard_floor(name) {
            v = v.max(floor);
        }
        params.set(name, v);
    }
}

/// Prior penalty only (no data term).
fn prior_penalty(params: &Params, prior0: &Params, rho: f32) -> f32 {
    if rho == 0.0 {
        return 0.0;
    }
    let mut pen = 0.0f64;
    for &name in knobs::CANDIDATE {
        let w = f64::from(params.get(name).unwrap_or(0.0));
        let w0 = f64::from(prior0.get(name).unwrap_or(0.0));
        let rw = f64::from(knobs::range_width(name));
        let z = (w - w0) / rw;
        pen += z * z;
    }
    rho * pen as f32
}

/// Single-threaded MSE over `samples` (used when outer loops are already parallel).
pub fn mse_serial_pub(samples: &[Sample], params: &Params, k: f32) -> f32 {
    mse_serial(samples, params, k)
}

fn mse_serial(samples: &[Sample], params: &Params, k: f32) -> f32 {
    if samples.is_empty() {
        return 0.0;
    }
    let mut sum = 0.0f64;
    for sample in samples {
        let e = evaluate(&sample.pos, params, &EVAL_L1).total();
        let pred = 1.0 / (1.0 + libm::expf(-k * e));
        let err = f64::from(sample.result) - f64::from(pred);
        sum += err * err;
    }
    (sum / samples.len() as f64) as f32
}

pub fn central_grad(
    samples: &[Sample],
    params: &Params,
    k: f32,
    prior0: &Params,
    rho: f32,
    active: &[&str],
    fd_frac: f32,
) -> Vec<f32> {
    // Parallel over parameters; serial reduction inside each trial keeps the
    // outer order deterministic (indexed collect).
    let parts: Vec<(f32, f32, f32)> = active
        .par_iter()
        .map(|&name| {
            let width = knobs::range_width(name);
            let h = (fd_frac * width).max(1e-5);
            let base = params.get(name).unwrap_or(0.0);
            let mut plus = params.clone();
            let mut minus = params.clone();
            plus.set(name, base + h);
            minus.set(name, base - h);
            project(&mut plus, &[name]);
            project(&mut minus, &[name]);
            let bp = plus.get(name).unwrap_or(base);
            let bm = minus.get(name).unwrap_or(base);
            let denom = (bp - bm).max(1e-8);
            let fp = mse_serial(samples, &plus, k) + prior_penalty(&plus, prior0, rho);
            let fm = mse_serial(samples, &minus, k) + prior_penalty(&minus, prior0, rho);
            (fp, fm, denom)
        })
        .collect();
    parts
        .into_iter()
        .map(|(fp, fm, denom)| (fp - fm) / denom)
        .collect()
}
