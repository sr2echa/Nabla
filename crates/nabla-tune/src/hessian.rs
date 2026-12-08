//! Finite-difference Hessian gauge fixing in range-normalised coordinates.

use nabla_core::Params;
use nalgebra::DMatrix;

use crate::knobs;
use crate::loss::{Sample, mse, project};

pub struct GaugeResult {
    pub frozen: Vec<String>,
    pub eigenvalues: Vec<f64>,
    pub smallest5_top: Vec<Vec<(String, f64)>>,
    pub cond_before: f64,
    pub cond_after: f64,
    pub active: Vec<&'static str>,
}

/// Build the Hessian of train MSE w.r.t. range-normalised parameters
/// $u_i = (w_i - w_i^\text{min}) / \mathrm{width}_i$ at the current defaults.
pub fn gauge_fix(
    samples: &[Sample],
    params: &Params,
    k: f32,
    candidates: &[&'static str],
    fd_frac: f32,
    eig_tol: f64,
) -> GaugeResult {
    let n = candidates.len();
    let mut h = DMatrix::<f64>::zeros(n, n);
    let widths: Vec<f32> = candidates.iter().map(|n| knobs::range_width(n)).collect();
    let steps: Vec<f32> = widths.iter().map(|&w| (fd_frac * w).max(1e-5)).collect();

    let f0 = mse(samples, params, k) as f64;

    // Diagonal: (f(x+h) - 2f + f(x-h)) / h_u^2 where h_u = h/width (normalised).
    let mut f_plus = vec![0.0f64; n];
    let mut f_minus = vec![0.0f64; n];
    for i in 0..n {
        let mut p = params.clone();
        let mut m = params.clone();
        let base = params.get(candidates[i]).unwrap_or(0.0);
        p.set(candidates[i], base + steps[i]);
        m.set(candidates[i], base - steps[i]);
        project(&mut p, &[candidates[i]]);
        project(&mut m, &[candidates[i]]);
        f_plus[i] = mse(samples, &p, k) as f64;
        f_minus[i] = mse(samples, &m, k) as f64;
        let hu = f64::from(steps[i] / widths[i]);
        h[(i, i)] = (f_plus[i] - 2.0 * f0 + f_minus[i]) / (hu * hu);
    }

    // Off-diagonal central mixed differences in normalised coords.
    // Parallel over unordered pairs; results collected then written in index order.
    use rayon::prelude::*;
    let pairs: Vec<(usize, usize)> = (0..n)
        .flat_map(|i| ((i + 1)..n).map(move |j| (i, j)))
        .collect();
    let pair_vals: Vec<((usize, usize), f64)> = pairs
        .par_iter()
        .map(|&(i, j)| {
            let base_i = params.get(candidates[i]).unwrap_or(0.0);
            let base_j = params.get(candidates[j]).unwrap_or(0.0);
            let mut pp = params.clone();
            let mut pm = params.clone();
            let mut mp = params.clone();
            let mut mm = params.clone();
            pp.set(candidates[i], base_i + steps[i]);
            pp.set(candidates[j], base_j + steps[j]);
            pm.set(candidates[i], base_i + steps[i]);
            pm.set(candidates[j], base_j - steps[j]);
            mp.set(candidates[i], base_i - steps[i]);
            mp.set(candidates[j], base_j + steps[j]);
            mm.set(candidates[i], base_i - steps[i]);
            mm.set(candidates[j], base_j - steps[j]);
            for p in [&mut pp, &mut pm, &mut mp, &mut mm] {
                project(p, &[candidates[i], candidates[j]]);
            }
            // Serial MSE inside: outer rayon already saturates cores.
            let fpp = crate::loss::mse_serial_pub(samples, &pp, k) as f64;
            let fpm = crate::loss::mse_serial_pub(samples, &pm, k) as f64;
            let fmp = crate::loss::mse_serial_pub(samples, &mp, k) as f64;
            let fmm = crate::loss::mse_serial_pub(samples, &mm, k) as f64;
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

    let sym = (&h + h.transpose()) * 0.5;
    let eig = sym.clone().symmetric_eigen();
    // Sort eigenvalues ascending; track original indices.
    let mut order: Vec<usize> = (0..n).collect();
    order.sort_by(|&a, &b| {
        eig.eigenvalues[a]
            .partial_cmp(&eig.eigenvalues[b])
            .unwrap_or(std::cmp::Ordering::Equal)
    });
    let eigenvalues: Vec<f64> = order.iter().map(|&i| eig.eigenvalues[i]).collect();
    let max_eig = eigenvalues
        .iter()
        .cloned()
        .fold(0.0f64, f64::max)
        .abs()
        .max(1e-30);
    let min_abs = eigenvalues
        .iter()
        .map(|e| e.abs())
        .fold(f64::INFINITY, f64::min);
    let cond_before = max_eig / min_abs.max(1e-30);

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

    // Freeze one param per near-null eigenvector.
    let mut frozen_set: Vec<bool> = vec![false; n];
    let mut frozen_names: Vec<String> = Vec::new();
    for &idx in &order {
        let lam = eig.eigenvalues[idx];
        if lam.abs() >= eig_tol * max_eig {
            continue;
        }
        let col = eig.eigenvectors.column(idx);
        // Among not-yet-frozen, pick largest |component|, tie-break by preference then name.
        let mut best: Option<(usize, f64, i32)> = None;
        for r in 0..n {
            if frozen_set[r] {
                continue;
            }
            let mag = col[r].abs();
            let pref = knobs::freeze_preference(candidates[r]);
            let cand = (r, mag, pref);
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
                best = Some(cand);
            }
        }
        if let Some((r, _, _)) = best {
            let max_mag = col.iter().map(|x| x.abs()).fold(0.0f64, f64::max);
            let mut chosen = r;
            // Prefer sigma_b / d_max over g_0 when they sit in the same null space.
            if candidates[r] == "g_0" {
                for name in ["sigma_b", "d_max"] {
                    if let Some(ai) = candidates.iter().position(|c| *c == name) {
                        if !frozen_set[ai] && col[ai].abs() >= 0.5 * max_mag {
                            chosen = ai;
                            break;
                        }
                    }
                }
            }
            // Do not freeze alpha_p unless the Hessian leaves no alternative.
            if candidates[chosen] == "alpha_p" {
                let mut alt = None;
                for r2 in 0..n {
                    if frozen_set[r2] || r2 == chosen {
                        continue;
                    }
                    if col[r2].abs() >= 0.25 * max_mag {
                        alt = Some(r2);
                        break;
                    }
                }
                if let Some(a) = alt {
                    chosen = a;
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

    // Condition number of the active principal submatrix (approx via remaining evals
    // recomputed on the sub-Hessian).
    let m = active.len();
    let cond_after = if m == 0 {
        1.0
    } else {
        let mut idx_map = Vec::new();
        for (i, &name) in candidates.iter().enumerate() {
            if active.contains(&name) {
                idx_map.push(i);
            }
        }
        let mut sub = DMatrix::<f64>::zeros(m, m);
        for a in 0..m {
            for b in 0..m {
                sub[(a, b)] = sym[(idx_map[a], idx_map[b])];
            }
        }
        let se = sub.symmetric_eigen();
        let mut ev: Vec<f64> = se.eigenvalues.iter().cloned().collect();
        ev.sort_by(|a, b| a.partial_cmp(b).unwrap());
        let mx = ev.iter().map(|e| e.abs()).fold(0.0f64, f64::max).max(1e-30);
        let mn = ev.iter().map(|e| e.abs()).fold(f64::INFINITY, f64::min);
        mx / mn.max(1e-30)
    };

    GaugeResult {
        frozen: frozen_names,
        eigenvalues,
        smallest5_top,
        cond_before,
        cond_after,
        active,
    }
}
