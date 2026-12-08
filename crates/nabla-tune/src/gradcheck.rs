//! M4 gradient / subsample checks in range-scaled **and** raw coordinates.
//!
//! Pass requires every check to succeed in both systems (`coordinates: "both"`).

use nalgebra::DMatrix;
use serde_json::{Value, json};

use crate::hessian::NF_REF_V01;
use crate::table;

/// Thresholds from `tune/configs/m4_thresholds.json` (coordinates must be "both").
#[derive(Clone, Debug)]
pub struct M4Thresholds {
    pub cosine_min: f64,
    pub norm_ratio_lo: f64,
    pub norm_ratio_hi: f64,
    pub s_max: f64,
    pub nf_ref: f64,
}

impl Default for M4Thresholds {
    fn default() -> Self {
        Self {
            cosine_min: 0.999,
            norm_ratio_lo: 0.97,
            norm_ratio_hi: 1.03,
            s_max: 0.05,
            nf_ref: NF_REF_V01,
        }
    }
}

impl M4Thresholds {
    pub fn from_json(v: &Value) -> Self {
        let mut t = Self::default();
        if let Some(c) = v.get("cosine_min").and_then(|x| x.as_f64()) {
            t.cosine_min = c;
        }
        if let Some(arr) = v.get("norm_ratio").and_then(|x| x.as_array())
            && arr.len() == 2
        {
            t.norm_ratio_lo = arr[0].as_f64().unwrap_or(t.norm_ratio_lo);
            t.norm_ratio_hi = arr[1].as_f64().unwrap_or(t.norm_ratio_hi);
        }
        if let Some(s) = v.get("s_max").and_then(|x| x.as_f64()) {
            t.s_max = s;
        }
        if let Some(n) = v.get("nf_ref").and_then(|x| x.as_f64()) {
            t.nf_ref = n;
        }
        t
    }
}

fn l2(v: &[f64]) -> f64 {
    v.iter().map(|x| x * x).sum::<f64>().sqrt()
}

fn cosine(a: &[f64], b: &[f64]) -> f64 {
    let na = l2(a);
    let nb = l2(b);
    if na < 1e-30 || nb < 1e-30 {
        return 0.0;
    }
    a.iter().zip(b.iter()).map(|(x, y)| x * y).sum::<f64>() / (na * nb)
}

/// Convert a raw-coordinate gradient to range-scaled: g_rs[k] = g_raw[k] * w_k.
pub fn raw_to_range(g_raw: &[f64], widths: &[f64]) -> Vec<f64> {
    g_raw
        .iter()
        .zip(widths.iter())
        .map(|(g, w)| g * w)
        .collect()
}

/// Convert a range-scaled gradient to raw: g_raw[k] = g_rs[k] / w_k.
pub fn range_to_raw(g_rs: &[f64], widths: &[f64]) -> Vec<f64> {
    g_rs.iter().zip(widths.iter()).map(|(g, w)| g / w).collect()
}

/// H_raw = D^{-1} H_rs D^{-1}.
pub fn hessian_raw_from_rs(h_rs: &DMatrix<f64>, widths: &[f64]) -> DMatrix<f64> {
    let n = widths.len();
    let mut h = DMatrix::<f64>::zeros(n, n);
    for i in 0..n {
        for j in 0..n {
            h[(i, j)] = h_rs[(i, j)] / (widths[i] * widths[j]);
        }
    }
    h
}

fn signed_eigensystem(h: &DMatrix<f64>) -> (Vec<f64>, DMatrix<f64>) {
    let eig = h.clone().symmetric_eigen();
    let n = eig.eigenvalues.len();
    let mut order: Vec<usize> = (0..n).collect();
    order.sort_by(|&a, &b| {
        eig.eigenvalues[a]
            .partial_cmp(&eig.eigenvalues[b])
            .unwrap_or(std::cmp::Ordering::Equal)
    });
    let eigenvalues: Vec<f64> = order.iter().map(|&i| eig.eigenvalues[i]).collect();
    let mut eigenvectors = DMatrix::<f64>::zeros(n, n);
    for (new_c, &old_c) in order.iter().enumerate() {
        for r in 0..n {
            eigenvectors[(r, new_c)] = eig.eigenvectors[(r, old_c)];
        }
    }
    (eigenvalues, eigenvectors)
}

fn top5(names: &[&str], col: nalgebra::DVectorView<'_, f64>) -> Vec<Value> {
    let mut comps: Vec<(usize, f64)> = (0..names.len()).map(|r| (r, col[r])).collect();
    comps.sort_by(|a, b| b.1.abs().partial_cmp(&a.1.abs()).unwrap());
    comps
        .into_iter()
        .take(5)
        .map(|(r, v)| json!({ "name": names[r], "loading": v }))
        .collect()
}

/// Range-scaled weak-mode s_i = |(Δg)·v_i| / max(|λ_i|, 2ρ).
pub fn weak_s_range_scaled(
    delta_g_rs: &[f64],
    eigenvalues: &[f64],
    eigenvectors: &DMatrix<f64>,
    rho: f64,
    nf_ref: f64,
) -> Vec<(usize, f64, f64)> {
    let max_abs = eigenvalues
        .iter()
        .map(|e| e.abs())
        .fold(0.0f64, f64::max)
        .max(1e-30);
    let cut = 1e-6 * max_abs;
    let floor = nf_ref;
    let mut out = Vec::new();
    for (i, &lam) in eigenvalues.iter().enumerate() {
        let a = lam.abs();
        if a < cut || a >= floor {
            continue;
        }
        let col = eigenvectors.column(i);
        let proj: f64 = delta_g_rs.iter().enumerate().map(|(r, g)| g * col[r]).sum();
        let s = proj.abs() / max_abs_denom(lam.abs(), 2.0 * rho);
        out.push((i, lam, s));
    }
    out
}

fn max_abs_denom(a: f64, b: f64) -> f64 {
    a.max(b).max(1e-12)
}

/// Raw weak-mode metric (pin23 ruling):
/// `ρ_raw = uᵀ diag(2ρ/w²) u` is the prior curvature along `u` (already includes
/// the factor of 2). Then
/// `δ = ((Δg_raw·u) / max(|μ|, ρ_raw)) · u` and `s = ‖D⁻¹ δ‖₂`.
///
/// When `D = I`, this matches the range-scaled `s_i` (required by the pin23
/// identity unit test). Using `max(|μ|, 2ρ_raw)` would double-count the 2.
pub fn weak_s_raw(
    delta_g_raw: &[f64],
    eigenvalues_raw: &[f64],
    eigenvectors_raw: &DMatrix<f64>,
    widths: &[f64],
    rho: f64,
    nf_ref_raw: f64,
) -> Vec<(usize, f64, f64)> {
    let n = widths.len();
    let max_abs = eigenvalues_raw
        .iter()
        .map(|e| e.abs())
        .fold(0.0f64, f64::max)
        .max(1e-30);
    let cut = 1e-6 * max_abs;
    let mut out = Vec::new();
    for (j, &mu) in eigenvalues_raw.iter().enumerate() {
        let a = mu.abs();
        if a < cut || a >= nf_ref_raw {
            continue;
        }
        let u = eigenvectors_raw.column(j);
        let mut rho_raw = 0.0f64;
        for k in 0..n {
            let w = widths[k];
            rho_raw += u[k] * u[k] * (2.0 * rho) / (w * w);
        }
        let proj: f64 = delta_g_raw.iter().enumerate().map(|(r, g)| g * u[r]).sum();
        let scale = proj / max_abs_denom(mu.abs(), rho_raw);
        // δ = scale · u  (raw Newton step along u)
        // s = ‖D^{-1} δ‖₂ = sqrt(sum_k (δ[k]/w_k)^2)
        let mut s2 = 0.0f64;
        for k in 0..n {
            let dk = scale * u[k] / widths[k];
            s2 += dk * dk;
        }
        out.push((j, mu, s2.sqrt()));
    }
    out
}

#[derive(Clone, Debug)]
pub struct GradcheckInput<'a> {
    pub names: &'a [&'a str],
    /// Loss-only gradient over full train, **range-scaled** (× width).
    pub g_full_rs: &'a [f64],
    /// Loss-only gradient over seeded 100k, **range-scaled**.
    pub g_100k_rs: &'a [f64],
    /// Coarse Hessian in range-scaled coordinates (column/row = names).
    pub h_rs: &'a DMatrix<f64>,
    /// Noise floor of H_rs (range-scaled), uncapped raw FD difference.
    pub noise_floor_rs: f64,
    /// Noise floor of H_raw (for raw weak labelling); if None, derived.
    pub noise_floor_raw: Option<f64>,
    pub rho: f64,
    pub thresholds: M4Thresholds,
    pub v01_full_grad_norm: Option<f64>,
}

#[derive(Clone, Debug)]
pub struct GradcheckResult {
    pub pass: bool,
    pub report: Value,
}

/// Run M4 checks in both coordinate systems.
pub fn run_gradcheck(input: GradcheckInput<'_>) -> GradcheckResult {
    let n = input.names.len();
    let widths: Vec<f64> = input
        .names
        .iter()
        .map(|nm| f64::from(table::range_width(nm)))
        .collect();

    let g_full_raw = range_to_raw(input.g_full_rs, &widths);
    let g_100k_raw = range_to_raw(input.g_100k_rs, &widths);

    let cosine_rs = cosine(input.g_full_rs, input.g_100k_rs);
    let cosine_raw = cosine(&g_full_raw, &g_100k_raw);
    let norm_full_rs = l2(input.g_full_rs);
    let norm_100k_rs = l2(input.g_100k_rs);
    let norm_full_raw = l2(&g_full_raw);
    let norm_100k_raw = l2(&g_100k_raw);
    let ratio_rs = if norm_full_rs < 1e-30 {
        1.0
    } else {
        norm_100k_rs / norm_full_rs
    };
    let ratio_raw = if norm_full_raw < 1e-30 {
        1.0
    } else {
        norm_100k_raw / norm_full_raw
    };

    let pass_cosine_rs = cosine_rs >= input.thresholds.cosine_min;
    let pass_cosine_raw = cosine_raw >= input.thresholds.cosine_min;
    let pass_ratio_rs =
        (input.thresholds.norm_ratio_lo..=input.thresholds.norm_ratio_hi).contains(&ratio_rs);
    let pass_ratio_raw =
        (input.thresholds.norm_ratio_lo..=input.thresholds.norm_ratio_hi).contains(&ratio_raw);

    let (evals_rs, evecs_rs) = signed_eigensystem(input.h_rs);
    let h_raw = hessian_raw_from_rs(input.h_rs, &widths);
    let (evals_raw, evecs_raw) = signed_eigensystem(&h_raw);

    let nf_ref_rs = input.noise_floor_rs.min(input.thresholds.nf_ref);
    // Cap raw weak labelling at the v0.1 raw floor when provided; else min with
    // a transformed reference (same numeric cap when D≈identity tests).
    let nf_ref_raw = input
        .noise_floor_raw
        .unwrap_or(input.noise_floor_rs)
        .min(input.thresholds.nf_ref);

    let delta_rs: Vec<f64> = input
        .g_100k_rs
        .iter()
        .zip(input.g_full_rs.iter())
        .map(|(a, b)| a - b)
        .collect();
    let delta_raw: Vec<f64> = g_100k_raw
        .iter()
        .zip(g_full_raw.iter())
        .map(|(a, b)| a - b)
        .collect();

    let weak_rs = weak_s_range_scaled(&delta_rs, &evals_rs, &evecs_rs, input.rho, nf_ref_rs);
    let weak_raw = weak_s_raw(
        &delta_raw, &evals_raw, &evecs_raw, &widths, input.rho, nf_ref_raw,
    );

    let pass_weak_rs = weak_rs.iter().all(|(_, _, s)| *s <= input.thresholds.s_max);
    let pass_weak_raw = weak_raw
        .iter()
        .all(|(_, _, s)| *s <= input.thresholds.s_max);

    let pass = pass_cosine_rs
        && pass_cosine_raw
        && pass_ratio_rs
        && pass_ratio_raw
        && pass_weak_rs
        && pass_weak_raw;

    // Report-only: s for all 46 range-scaled modes.
    let mut s_all_rs = Vec::new();
    let mut max_s_all = 0.0f64;
    for (i, &lam) in evals_rs.iter().enumerate() {
        let col = evecs_rs.column(i);
        let proj: f64 = delta_rs.iter().enumerate().map(|(r, g)| g * col[r]).sum();
        let s = proj.abs() / max_abs_denom(lam.abs(), 2.0 * input.rho);
        max_s_all = max_s_all.max(s);
        s_all_rs.push(json!({ "i": i, "lambda": lam, "s": s }));
    }

    let weak_rs_json: Vec<Value> = weak_rs
        .iter()
        .map(|&(i, lam, s)| {
            let col = evecs_rs.column(i);
            let g_full_proj: f64 = input
                .g_full_rs
                .iter()
                .enumerate()
                .map(|(r, g)| g * col[r])
                .sum();
            let g_100k_proj: f64 = input
                .g_100k_rs
                .iter()
                .enumerate()
                .map(|(r, g)| g * col[r])
                .sum();
            json!({
                "lambda": lam,
                "s": s,
                "g_full_proj": g_full_proj,
                "g_100k_proj": g_100k_proj,
                "pass": s <= input.thresholds.s_max,
                "top5": top5(input.names, col),
            })
        })
        .collect();

    let weak_raw_json: Vec<Value> = weak_raw
        .iter()
        .map(|&(j, mu, s)| {
            let col = evecs_raw.column(j);
            json!({
                "mu": mu,
                "s": s,
                "pass": s <= input.thresholds.s_max,
                "top5": top5(input.names, col),
            })
        })
        .collect();

    // Largest |g_full| components relative error (range-scaled).
    let mut order: Vec<usize> = (0..n).collect();
    order.sort_by(|&a, &b| {
        input.g_full_rs[b]
            .abs()
            .partial_cmp(&input.g_full_rs[a].abs())
            .unwrap_or(std::cmp::Ordering::Equal)
    });
    let top10_rel: Vec<Value> = order
        .iter()
        .take(10)
        .map(|&i| {
            let gf = input.g_full_rs[i];
            let g1 = input.g_100k_rs[i];
            let rel = if gf.abs() < 1e-30 {
                0.0
            } else {
                (g1 - gf).abs() / gf.abs()
            };
            json!({ "name": input.names[i], "g_full": gf, "g_100k": g1, "rel_err": rel })
        })
        .collect();

    let n_neg = evals_rs.iter().filter(|&&e| e < 0.0).count();
    let n_neg_above = evals_rs
        .iter()
        .filter(|&&e| e < 0.0 && e.abs() >= nf_ref_rs)
        .count();

    let report = json!({
        "job": "gradcheck",
        "coordinates": "both",
        "rho": input.rho,
        "thresholds": {
            "cosine_min": input.thresholds.cosine_min,
            "norm_ratio": [input.thresholds.norm_ratio_lo, input.thresholds.norm_ratio_hi],
            "s_max": input.thresholds.s_max,
            "nf_ref": input.thresholds.nf_ref,
            "nf_ref_rs_used": nf_ref_rs,
            "nf_ref_raw_used": nf_ref_raw,
        },
        "range_scaled": {
            "cosine": cosine_rs,
            "norm_ratio": ratio_rs,
            "norm_full": norm_full_rs,
            "pass_cosine": pass_cosine_rs,
            "pass_ratio": pass_ratio_rs,
            "pass_weak": pass_weak_rs,
            "weak_modes": weak_rs_json,
        },
        "raw": {
            "cosine": cosine_raw,
            "norm_ratio": ratio_raw,
            "norm_full": norm_full_raw,
            "pass_cosine": pass_cosine_raw,
            "pass_ratio": pass_ratio_raw,
            "pass_weak": pass_weak_raw,
            "weak_modes": weak_raw_json,
            "s_definition": "||D^{-1} δ_j||_2 with δ_j = ((Δg_raw·u_j)/max(|μ_j|,ρ_raw)) u_j, ρ_raw = u^T diag(2ρ/w²) u (prior curvature; already includes the 2)",
        },
        // Convenience mirrors (range-scaled primary fields for older readers).
        "cosine": cosine_rs,
        "norm_ratio": ratio_rs,
        "cosine_raw": cosine_raw,
        "norm_ratio_raw": ratio_raw,
        "pass_cosine": pass_cosine_rs && pass_cosine_raw,
        "pass_ratio": pass_ratio_rs && pass_ratio_raw,
        "pass_weak": pass_weak_rs && pass_weak_raw,
        "pass": pass,
        "s_all_range_scaled": s_all_rs,
        "max_s_all": max_s_all,
        "g_full_norm_rs": norm_full_rs,
        "g_full_norm_over_v01": input.v01_full_grad_norm.map(|x| {
            if x.abs() < 1e-30 { f64::NAN } else { norm_full_rs / x }
        }),
        "top10_rel_err": top10_rel,
        "n_negative": n_neg,
        "n_negative_above_floor": n_neg_above,
        "noise_floor_rs": input.noise_floor_rs,
    });

    GradcheckResult { pass, report }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn identical_grads_pass_both() {
        let h = DMatrix::from_diagonal(&nalgebra::DVector::from_vec(vec![1.0, 2.0]));
        let widths = [1.0, 1.0];
        let delta = vec![0.0, 0.0];
        let (evals, evecs) = signed_eigensystem(&h);
        let rs = weak_s_range_scaled(&delta, &evals, &evecs, 1e-4, 0.5);
        let raw = weak_s_raw(&delta, &evals, &evecs, &widths, 1e-4, 0.5);
        assert!(rs.iter().all(|(_, _, s)| *s < 1e-15));
        assert!(raw.iter().all(|(_, _, s)| *s < 1e-15));
    }

    #[test]
    fn identity_d_raw_matches_range_scaled_s() {
        // Diagonal H, D = I → raw and range-scaled s identical.
        let widths = [1.0, 1.0, 1.0];
        let evals = vec![3e-6, 1.0, 2.0];
        let evecs = DMatrix::<f64>::identity(3, 3);
        // Perturb g along the weak mode by 0.1 range units.
        let mut delta = vec![0.0, 0.0, 0.0];
        delta[0] = 0.1; // mode 0 loading is e0
        let rho = 1e-4;
        let nf = 1e-3;
        let rs = weak_s_range_scaled(&delta, &evals, &evecs, rho, nf);
        let raw = weak_s_raw(&delta, &evals, &evecs, &widths, rho, nf);
        assert_eq!(rs.len(), 1);
        assert_eq!(raw.len(), 1);
        assert!(
            (rs[0].2 - raw[0].2).abs() < 1e-12,
            "rs={} raw={}",
            rs[0].2,
            raw[0].2
        );
        // With ρ=1e-4, denom = max(3e-6, 2e-4)=2e-4; s = 0.1/2e-4 = 500 → fail.
        assert!(rs[0].2 > 0.05);
    }

    #[test]
    fn larger_rho_can_pass_same_perturbation() {
        let widths = [1.0, 1.0, 1.0];
        let evals = vec![3e-6, 1.0, 2.0];
        let evecs = DMatrix::<f64>::identity(3, 3);
        let delta = vec![0.1, 0.0, 0.0];
        let nf = 1e-3;
        // ρ=1e-3 → denom = max(3e-6, 2e-3)=2e-3; s = 0.1/2e-3 = 50 still > 0.05
        // Use a smaller perturbation so ρ changes the pass/fail boundary.
        let delta_small = vec![1e-4, 0.0, 0.0];
        let s_lo = weak_s_range_scaled(&delta_small, &evals, &evecs, 1e-4, nf)[0].2;
        let s_hi = weak_s_range_scaled(&delta_small, &evals, &evecs, 1e-3, nf)[0].2;
        // denom 2ρ: 2e-4 vs 2e-3 → s_hi = 0.1 * s_lo
        assert!((s_lo / s_hi - 10.0).abs() < 1e-9, "s_lo={s_lo} s_hi={s_hi}");
        assert!(s_lo > 0.05);
        assert!(s_hi <= 0.05);
        let _ = (widths, delta);
        let raw_hi = weak_s_raw(&delta_small, &evals, &evecs, &widths, 1e-3, nf)[0].2;
        assert!((raw_hi - s_hi).abs() < 1e-12);
    }
}
