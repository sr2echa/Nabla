//! Deterministic f64 Texel MSE (Brier) and logistic scale fit.

use nabla_core::{EvalConfig, Params, evaluate};
use rayon::prelude::*;
use shakmaty::Chess;

use crate::table;

pub const EVAL_L1: EvalConfig = EvalConfig {
    realisable_capture: false,
    disabled: 0,
};

/// Chunk size for ordered parallel MSE reduction.
pub const CHUNK: usize = 4096;

#[derive(Clone)]
pub struct Sample {
    pub pos: Chess,
    pub result: f32,
    /// Optional game id for bootstrap / game-level resampling.
    pub game_id: Option<String>,
}

/// Pairwise (binary-tree) sum in index order — deterministic across platforms.
pub fn pairwise_sum(vals: &[f64]) -> f64 {
    if vals.is_empty() {
        return 0.0;
    }
    let mut layer: Vec<f64> = vals.to_vec();
    while layer.len() > 1 {
        let mut next = Vec::with_capacity(layer.len().div_ceil(2));
        let mut i = 0;
        while i + 1 < layer.len() {
            next.push(layer[i] + layer[i + 1]);
            i += 2;
        }
        if i < layer.len() {
            next.push(layer[i]);
        }
        layer = next;
    }
    layer[0]
}

fn logistic(k: f64, e: f64) -> f64 {
    1.0 / (1.0 + libm::exp(-k * e))
}

/// Per-position squared Brier errors under `cfg` (same order as `samples`).
pub fn sqerrs_with_config(
    samples: &[Sample],
    params: &Params,
    k: f64,
    cfg: &EvalConfig,
) -> Vec<f64> {
    let n_chunks = samples.len().div_ceil(CHUNK);
    let mut chunks: Vec<Vec<f64>> = (0..n_chunks).map(|_| Vec::new()).collect();
    chunks.par_iter_mut().enumerate().for_each(|(i, slot)| {
        let start = i * CHUNK;
        let end = (start + CHUNK).min(samples.len());
        slot.reserve(end - start);
        for sample in &samples[start..end] {
            let e = f64::from(evaluate(&sample.pos, params, cfg).total());
            let pred = logistic(k, e);
            let err = f64::from(sample.result) - pred;
            slot.push(err * err);
        }
    });
    let mut out = Vec::with_capacity(samples.len());
    for c in chunks {
        out.extend(c);
    }
    out
}

/// Ordered parallel reduction: pairwise sum inside each chunk, then pairwise
/// combine chunk partials in chunk-index order.
pub fn mse_with_config(samples: &[Sample], params: &Params, k: f64, cfg: &EvalConfig) -> f64 {
    if samples.is_empty() {
        return 0.0;
    }
    let errs = sqerrs_with_config(samples, params, k, cfg);
    pairwise_sum(&errs) / samples.len() as f64
}

pub fn mse(samples: &[Sample], params: &Params, k: f64) -> f64 {
    mse_with_config(samples, params, k, &EVAL_L1)
}

/// Serial MSE (for FD trials already under an outer parallel loop).
pub fn mse_serial(samples: &[Sample], params: &Params, k: f64) -> f64 {
    if samples.is_empty() {
        return 0.0;
    }
    let mut errs = Vec::with_capacity(samples.len());
    for sample in samples {
        let e = f64::from(evaluate(&sample.pos, params, &EVAL_L1).total());
        let pred = logistic(k, e);
        let err = f64::from(sample.result) - pred;
        errs.push(err * err);
    }
    pairwise_sum(&errs) / samples.len() as f64
}

fn prior_penalty(params: &Params, prior0: &Params, rho: f64, active: &[&str]) -> f64 {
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

pub fn mse_with_prior(
    samples: &[Sample],
    params: &Params,
    k: f64,
    prior0: &Params,
    rho: f64,
    active: &[&str],
) -> f64 {
    mse(samples, params, k) + prior_penalty(params, prior0, rho, active)
}

/// Golden-section search on `k ∈ [0.05, 2.0]` minimising MSE. Asserts an
/// interior minimiser (not on the bracket boundary).
pub fn fit_scale(samples: &[Sample], params: &Params) -> f64 {
    let evals: Vec<(f64, f64)> = samples
        .iter()
        .map(|s| {
            (
                f64::from(evaluate(&s.pos, params, &EVAL_L1).total()),
                f64::from(s.result),
            )
        })
        .collect();
    let score = |k: f64| -> f64 {
        let mut errs = Vec::with_capacity(evals.len());
        for &(e, r) in &evals {
            let pred = logistic(k, e);
            let err = r - pred;
            errs.push(err * err);
        }
        pairwise_sum(&errs) / evals.len() as f64
    };

    let phi = 0.618_033_988_749_894_8_f64;
    let mut a = 0.05_f64;
    let mut b = 2.0_f64;
    let mut c = b - phi * (b - a);
    let mut d = a + phi * (b - a);
    let mut fc = score(c);
    let mut fd = score(d);
    for _ in 0..80 {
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
    let k = 0.5 * (a + b);
    assert!(
        k > 0.05 + 1e-4 && k < 2.0 - 1e-4,
        "fit_scale hit boundary: k={k} (expected interior of [0.05, 2.0])"
    );
    k
}

/// Project active coefficients onto ranges, optionally applying hard floors.
pub fn project(params: &mut Params, active: &[&str], apply_floors: bool) {
    for &name in active {
        let Some((lo, hi)) = Params::range(name) else {
            continue;
        };
        let mut v = params.get(name).unwrap_or(0.0).clamp(lo, hi);
        if apply_floors && let Some(floor) = table::floor(name) {
            v = v.max(floor);
        }
        params.set(name, v);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pairwise_sum_matches_sequential_for_powers_of_two() {
        let vals: Vec<f64> = (0..16).map(|i| (i as f64) * 0.1).collect();
        let mut seq = 0.0;
        for &v in &vals {
            seq += v;
        }
        assert_eq!(pairwise_sum(&vals).to_bits(), seq.to_bits());
    }

    #[test]
    fn project_respects_optional_floors() {
        let mut p = Params::default();
        p.set("chi", 0.01);
        project(&mut p, &["chi"], true);
        assert!((p.chi - 0.10).abs() < 1e-6);
        p.set("chi", 0.01);
        project(&mut p, &["chi"], false);
        assert!((p.chi - 0.01).abs() < 1e-6);
    }
}
