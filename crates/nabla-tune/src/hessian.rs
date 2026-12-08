//! Finite-difference Hessian gauge fixing in range-normalised coordinates.

use nabla_core::Params;
use nalgebra::DMatrix;
use rayon::prelude::*;

use crate::loss::{Sample, mse_serial, project};
use crate::table;

/// FD step fraction of range width (noise probe uses half of this).
pub const HESS_FD_FRAC: f32 = 1e-2;

pub struct GaugeResult {
    pub frozen: Vec<String>,
    pub eigenvalues: Vec<f64>,
    pub negative_evals: Vec<f64>,
    pub smallest5_top: Vec<Vec<(String, f64)>>,
    pub cond_before: f64,
    pub cond_after: f64,
    pub active: Vec<&'static str>,
    pub noise_floor: f64,
    /// Report-only 50×50 block eigenvalues (46 T + 4 θ).
    pub report_50_eigenvalues: Vec<f64>,
}

fn build_hessian(
    samples: &[Sample],
    params: &Params,
    k: f64,
    names: &[&str],
    fd_frac: f32,
) -> DMatrix<f64> {
    let n = names.len();
    let mut h = DMatrix::<f64>::zeros(n, n);
    let widths: Vec<f32> = names.iter().map(|n| table::range_width(n)).collect();
    let steps: Vec<f32> = widths.iter().map(|&w| (fd_frac * w).max(1e-5)).collect();
    let f0 = mse_serial(samples, params, k);

    let mut f_plus = vec![0.0f64; n];
    let mut f_minus = vec![0.0f64; n];
    for i in 0..n {
        let mut p = params.clone();
        let mut m = params.clone();
        let base = params.get(names[i]).unwrap_or(0.0);
        p.set(names[i], base + steps[i]);
        m.set(names[i], base - steps[i]);
        project(&mut p, &[names[i]], true);
        project(&mut m, &[names[i]], true);
        f_plus[i] = mse_serial(samples, &p, k);
        f_minus[i] = mse_serial(samples, &m, k);
        let hu = f64::from(steps[i] / widths[i]);
        h[(i, i)] = (f_plus[i] - 2.0 * f0 + f_minus[i]) / (hu * hu);
    }

    let pairs: Vec<(usize, usize)> = (0..n)
        .flat_map(|i| ((i + 1)..n).map(move |j| (i, j)))
        .collect();
    let pair_vals: Vec<((usize, usize), f64)> = pairs
        .par_iter()
        .map(|&(i, j)| {
            let base_i = params.get(names[i]).unwrap_or(0.0);
            let base_j = params.get(names[j]).unwrap_or(0.0);
            let mut pp = params.clone();
            let mut pm = params.clone();
            let mut mp = params.clone();
            let mut mm = params.clone();
            pp.set(names[i], base_i + steps[i]);
            pp.set(names[j], base_j + steps[j]);
            pm.set(names[i], base_i + steps[i]);
            pm.set(names[j], base_j - steps[j]);
            mp.set(names[i], base_i - steps[i]);
            mp.set(names[j], base_j + steps[j]);
            mm.set(names[i], base_i - steps[i]);
            mm.set(names[j], base_j - steps[j]);
            for p in [&mut pp, &mut pm, &mut mp, &mut mm] {
                project(p, &[names[i], names[j]], true);
            }
            let fpp = mse_serial(samples, &pp, k);
            let fpm = mse_serial(samples, &pm, k);
            let fmp = mse_serial(samples, &mp, k);
            let fmm = mse_serial(samples, &mm, k);
            let hu = f64::from(steps[i] / widths[i]);
            let hv = f64::from(steps[j] / widths[j]);
            let hij = (fpp - fpm - fmp + fmm) / (4.0 * hu * hv);
            ((i, j), hij)
        })
        .collect();
    for ((i, j), hij) in pair_vals {
        h[(i, j)] = hij;
        h[(j, i)] = hij;
    }
    (&h + h.transpose()) * 0.5
}

fn noise_floor_from_repeat(
    samples: &[Sample],
    params: &Params,
    k: f64,
    names: &[&str],
    h_coarse: &DMatrix<f64>,
) -> f64 {
    // Repeat at half step (5e-3 width) and take max absolute entry difference.
    let h_fine = build_hessian(samples, params, k, names, HESS_FD_FRAC * 0.5);
    let n = names.len();
    let mut max_diff = 0.0f64;
    for i in 0..n {
        for j in 0..n {
            max_diff = max_diff.max((h_coarse[(i, j)] - h_fine[(i, j)]).abs());
        }
    }
    max_diff
}

/// Gauge-fix the 46×46 T-block; also build a report-only 50×50 with θ.
pub fn gauge_fix(
    samples: &[Sample],
    params: &Params,
    k: f64,
    candidates: &[&'static str],
) -> GaugeResult {
    let n = candidates.len();
    let h = build_hessian(samples, params, k, candidates, HESS_FD_FRAC);
    let noise_floor = noise_floor_from_repeat(samples, params, k, candidates, &h);

    let eig = h.clone().symmetric_eigen();
    let mut order: Vec<usize> = (0..n).collect();
    order.sort_by(|&a, &b| {
        eig.eigenvalues[a]
            .partial_cmp(&eig.eigenvalues[b])
            .unwrap_or(std::cmp::Ordering::Equal)
    });
    let eigenvalues: Vec<f64> = order.iter().map(|&i| eig.eigenvalues[i]).collect();
    let negative_evals: Vec<f64> = eigenvalues.iter().copied().filter(|&e| e < 0.0).collect();
    let max_eig = eigenvalues
        .iter()
        .map(|e| e.abs())
        .fold(0.0f64, f64::max)
        .max(1e-30);
    let min_abs = eigenvalues
        .iter()
        .map(|e| e.abs())
        .fold(f64::INFINITY, f64::min);
    let cond_before = max_eig / min_abs.max(1e-30);
    let null_tol = (1e-6 * max_eig).max(noise_floor);

    let mut smallest5_top = Vec::new();
    for &idx in order.iter().take(5) {
        let col = eig.eigenvectors.column(idx);
        let mut comps: Vec<(usize, f64)> = (0..n).map(|r| (r, col[r])).collect();
        comps.sort_by(|a, b| b.1.abs().partial_cmp(&a.1.abs()).unwrap());
        smallest5_top.push(
            comps
                .into_iter()
                .take(5)
                .map(|(r, v)| (candidates[r].to_string(), v))
                .collect(),
        );
    }

    let mut frozen_set = vec![false; n];
    let mut frozen_names = Vec::new();
    for &idx in &order {
        let lam = eig.eigenvalues[idx];
        if lam.abs() >= null_tol {
            continue;
        }
        let col = eig.eigenvectors.column(idx);
        let mut best: Option<(usize, f64, i32)> = None;
        for r in 0..n {
            if frozen_set[r] {
                continue;
            }
            // Never freeze θ (should not appear in the T-block anyway).
            if table::theta_names().contains(&candidates[r]) {
                continue;
            }
            let mag = col[r].abs();
            let pref = table::freeze_preference(candidates[r]);
            let take = match best {
                None => true,
                Some((_, bm, bp)) => {
                    if (mag - bm).abs() > 1e-12 {
                        mag > bm
                    } else if pref != bp {
                        pref > bp
                    } else {
                        candidates[r] < candidates[best.unwrap().0]
                    }
                }
            };
            if take {
                best = Some((r, mag, pref));
            }
        }
        if let Some((r, _, _)) = best {
            let max_mag = col.iter().map(|x| x.abs()).fold(0.0f64, f64::max);
            let mut chosen = r;
            if candidates[r] == "g_0" {
                for name in ["sigma_b", "d_max"] {
                    if let Some(ai) = candidates.iter().position(|c| *c == name)
                        && !frozen_set[ai]
                        && col[ai].abs() >= 0.5 * max_mag
                    {
                        chosen = ai;
                        break;
                    }
                }
            }
            frozen_set[chosen] = true;
            frozen_names.push(candidates[chosen].to_string());
        }
    }

    let active: Vec<&'static str> = candidates
        .iter()
        .enumerate()
        .filter(|(i, _)| !frozen_set[*i])
        .map(|(_, n)| *n)
        .collect();

    let m = active.len();
    let cond_after = if m == 0 {
        1.0
    } else {
        let idx_map: Vec<usize> = candidates
            .iter()
            .enumerate()
            .filter_map(|(i, name)| active.contains(name).then_some(i))
            .collect();
        let mut sub = DMatrix::<f64>::zeros(m, m);
        for a in 0..m {
            for b in 0..m {
                sub[(a, b)] = h[(idx_map[a], idx_map[b])];
            }
        }
        let se = sub.symmetric_eigen();
        let mx = se
            .eigenvalues
            .iter()
            .map(|e| e.abs())
            .fold(0.0f64, f64::max)
            .max(1e-30);
        let mn = se
            .eigenvalues
            .iter()
            .map(|e| e.abs())
            .fold(f64::INFINITY, f64::min);
        mx / mn.max(1e-30)
    };

    // Report-only 50×50: T-block ∪ θ.
    let mut report_names: Vec<&str> = candidates.to_vec();
    for &th in table::theta_names() {
        if !report_names.contains(&th) {
            report_names.push(th);
        }
    }
    let report_h = build_hessian(samples, params, k, &report_names, HESS_FD_FRAC);
    let report_eig = report_h.symmetric_eigen();
    let mut report_50_eigenvalues: Vec<f64> = report_eig.eigenvalues.iter().cloned().collect();
    report_50_eigenvalues.sort_by(|a, b| a.partial_cmp(b).unwrap());

    GaugeResult {
        frozen: frozen_names,
        eigenvalues,
        negative_evals,
        smallest5_top,
        cond_before,
        cond_after,
        active,
        noise_floor,
        report_50_eigenvalues,
    }
}

/// Hessian eigenvalues at an arbitrary point (post-fit report).
pub fn eigenvalues_at(samples: &[Sample], params: &Params, k: f64, names: &[&str]) -> Vec<f64> {
    let h = build_hessian(samples, params, k, names, HESS_FD_FRAC);
    let eig = h.symmetric_eigen();
    let mut v: Vec<f64> = eig.eigenvalues.iter().cloned().collect();
    v.sort_by(|a, b| a.partial_cmp(b).unwrap());
    v
}
