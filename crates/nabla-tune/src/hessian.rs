//! Finite-difference Hessian gauge fixing in range-normalised coordinates.
//!
//! Gauge rule v2.2: `null_tol = 1e-6 * max|λ|` (noise floor reported, not part
//! of the cut). χ and θ_* are excluded from freeze candidates.

use nabla_core::Params;
use nalgebra::DMatrix;
use rayon::prelude::*;
use serde_json::{Value, json};

use crate::loss::{Sample, mse_serial, project};
use crate::table;

/// FD step fraction of range width (noise probe uses half of this).
pub const HESS_FD_FRAC: f32 = 1e-2;

/// Cap used when labelling weak modes for M4 / §6 (v0.1 floor).
pub const NF_REF_V01: f64 = 1.3989209416731497e-4;

/// Gauge rule identifier written into freezes / hessian JSON.
pub const GAUGE_RULE: &str = "v2.2";

#[derive(Clone, Debug)]
pub struct WeakMode {
    pub lambda: f64,
    pub abs_over_floor: f64,
    pub top5: Vec<(String, f64)>,
}

#[derive(Clone, Debug)]
pub struct FreezeDecision {
    pub frozen: Vec<String>,
    pub null_tol: f64,
    pub gauge_rule: &'static str,
    pub weak: Vec<WeakMode>,
    pub below_cut: Vec<f64>,
    pub max_abs_eig: f64,
    pub noise_floor: f64,
    pub most_negative5_top: Vec<Vec<(String, f64)>>,
    pub n_negative: usize,
    pub n_negative_above_floor: usize,
    pub eigenvalues_asc: Vec<f64>,
}

#[derive(Clone, Debug)]
pub struct GaugeResult {
    pub frozen: Vec<String>,
    pub eigenvalues: Vec<f64>,
    pub negative_evals: Vec<f64>,
    pub most_negative5_top: Vec<Vec<(String, f64)>>,
    pub weak_modes: Vec<WeakMode>,
    pub cond_before: f64,
    pub cond_after: f64,
    pub active: Vec<&'static str>,
    pub noise_floor: f64,
    pub noise_floor_raw: f64,
    pub null_tol: f64,
    pub max_abs_eig: f64,
    pub gauge_rule: &'static str,
    pub n_negative: usize,
    pub n_negative_above_floor: usize,
    pub fd_quality_fail: bool,
    pub fd_step_used: f32,
    /// Report-only 50×50 block eigenvalues (46 T + 4 θ).
    pub report_50_eigenvalues: Vec<f64>,
    /// Eigenvectors of the 50-block for modes with |λ| < noise_floor.
    pub report_50_weak_eigenvectors: Vec<Value>,
    pub dump: Option<HessianDump>,
}

#[derive(Clone, Debug)]
pub struct HessianDump {
    pub names: Vec<String>,
    pub step_coarse: f64,
    pub step_fine: f64,
    pub coarse: DMatrix<f64>,
    pub fine: DMatrix<f64>,
    pub eigenvalues_coarse: Vec<f64>,
    pub eigenvalues_fine: Vec<f64>,
    pub eigenvectors_coarse: DMatrix<f64>,
    pub noise_floor: f64,
}

/// Build the FD Hessian in range-scaled coordinates. Public for dump tests.
pub fn build_hessian(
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

fn noise_floor_between(h_a: &DMatrix<f64>, h_b: &DMatrix<f64>) -> f64 {
    let n = h_a.nrows();
    let mut max_diff = 0.0f64;
    for i in 0..n {
        for j in 0..n {
            max_diff = max_diff.max((h_a[(i, j)] - h_b[(i, j)]).abs());
        }
    }
    max_diff
}

fn top5_loadings(col: nalgebra::DVectorView<'_, f64>, names: &[&str]) -> Vec<(String, f64)> {
    let n = names.len();
    let mut comps: Vec<(usize, f64)> = (0..n).map(|r| (r, col[r])).collect();
    comps.sort_by(|a, b| b.1.abs().partial_cmp(&a.1.abs()).unwrap());
    comps
        .into_iter()
        .take(5)
        .map(|(r, v)| (names[r].to_string(), v))
        .collect()
}

fn is_excluded_freeze_candidate(name: &str) -> bool {
    name == "chi" || table::theta_names().contains(&name)
}

/// Pure gauge decision (v2.2). Testable without building a Hessian.
pub fn select_freezes(
    eigenvalues: &[f64],
    eigenvectors: &DMatrix<f64>,
    names: &[&str],
    noise_floor: f64,
) -> Result<FreezeDecision, String> {
    let n = names.len();
    assert_eq!(eigenvalues.len(), n);
    assert_eq!(eigenvectors.nrows(), n);
    assert_eq!(eigenvectors.ncols(), n);

    let max_abs_eig = eigenvalues
        .iter()
        .map(|e| e.abs())
        .fold(0.0f64, f64::max)
        .max(1e-30);
    let null_tol = 1e-6 * max_abs_eig;

    let mut order: Vec<usize> = (0..n).collect();
    order.sort_by(|&a, &b| {
        eigenvalues[a]
            .partial_cmp(&eigenvalues[b])
            .unwrap_or(std::cmp::Ordering::Equal)
    });
    let eigenvalues_asc: Vec<f64> = order.iter().map(|&i| eigenvalues[i]).collect();

    let mut most_negative5_top = Vec::new();
    for &idx in order.iter().take(5) {
        most_negative5_top.push(top5_loadings(eigenvectors.column(idx), names));
    }

    // Weak modes: 1e-6·max|λ| ≤ |λ| < noise_floor, ordered by |λ|.
    let mut weak_idx: Vec<usize> = (0..n)
        .filter(|&i| {
            let a = eigenvalues[i].abs();
            a >= null_tol && a < noise_floor
        })
        .collect();
    weak_idx.sort_by(|&a, &b| {
        eigenvalues[a]
            .abs()
            .partial_cmp(&eigenvalues[b].abs())
            .unwrap_or(std::cmp::Ordering::Equal)
    });
    let weak: Vec<WeakMode> = weak_idx
        .iter()
        .map(|&i| WeakMode {
            lambda: eigenvalues[i],
            abs_over_floor: eigenvalues[i].abs() / noise_floor.max(1e-30),
            top5: top5_loadings(eigenvectors.column(i), names),
        })
        .collect();

    let n_negative = eigenvalues.iter().filter(|&&e| e < 0.0).count();
    let n_negative_above_floor = eigenvalues
        .iter()
        .filter(|&&e| e < 0.0 && e.abs() >= noise_floor)
        .count();

    let mut frozen_set = vec![false; n];
    let mut frozen_names = Vec::new();
    let mut below_cut = Vec::new();

    for &idx in &order {
        let lam = eigenvalues[idx];
        if lam.abs() >= null_tol {
            continue;
        }
        below_cut.push(lam);
        let col = eigenvectors.column(idx);
        let mut best: Option<(usize, f64, i32)> = None;
        for r in 0..n {
            if frozen_set[r] || is_excluded_freeze_candidate(names[r]) {
                continue;
            }
            let mag = col[r].abs();
            let pref = table::freeze_preference(names[r]);
            let take = match best {
                None => true,
                Some((_, bm, bp)) => {
                    if (mag - bm).abs() > 1e-12 {
                        mag > bm
                    } else if pref != bp {
                        pref > bp
                    } else {
                        names[r] < names[best.unwrap().0]
                    }
                }
            };
            if take {
                best = Some((r, mag, pref));
            }
        }
        let Some((r, _, _)) = best else {
            return Err(format!(
                "gauge v2.2: no eligible knob for below-cut direction λ={lam:.8e} (χ/θ excluded)"
            ));
        };
        let max_mag = col.iter().map(|x| x.abs()).fold(0.0f64, f64::max);
        let mut chosen = r;
        if names[r] == "g_0" {
            for name in ["sigma_b", "d_max"] {
                if let Some(ai) = names.iter().position(|c| *c == name)
                    && !frozen_set[ai]
                    && !is_excluded_freeze_candidate(names[ai])
                    && col[ai].abs() >= 0.5 * max_mag
                {
                    chosen = ai;
                    break;
                }
            }
        }
        frozen_set[chosen] = true;
        frozen_names.push(names[chosen].to_string());
    }

    Ok(FreezeDecision {
        frozen: frozen_names,
        null_tol,
        gauge_rule: GAUGE_RULE,
        weak,
        below_cut,
        max_abs_eig,
        noise_floor,
        most_negative5_top,
        n_negative,
        n_negative_above_floor,
        eigenvalues_asc,
    })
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

/// Gauge-fix the 46×46 T-block; optionally dump coarse/fine matrices.
pub fn gauge_fix(
    samples: &[Sample],
    params: &Params,
    k: f64,
    candidates: &[&'static str],
    dump: bool,
) -> Result<GaugeResult, String> {
    gauge_fix_with_steps(samples, params, k, candidates, dump, HESS_FD_FRAC)
}

fn gauge_fix_with_steps(
    samples: &[Sample],
    params: &Params,
    k: f64,
    candidates: &[&'static str],
    dump: bool,
    coarse_frac: f32,
) -> Result<GaugeResult, String> {
    let fine_frac = coarse_frac * 0.5;
    let h_coarse = build_hessian(samples, params, k, candidates, coarse_frac);
    let h_fine = build_hessian(samples, params, k, candidates, fine_frac);
    let noise_floor_raw = noise_floor_between(&h_coarse, &h_fine);

    let fd_quality_fail = fd_quality_failed(noise_floor_raw);
    if fd_quality_fail && (coarse_frac - HESS_FD_FRAC).abs() < 1e-12 {
        // Recompute at 5e-3 step and label from that; never label from a failed floor.
        return gauge_fix_with_steps(samples, params, k, candidates, dump, HESS_FD_FRAC * 0.5).map(
            |mut g| {
                g.fd_quality_fail = true;
                g.noise_floor_raw = noise_floor_raw;
                g
            },
        );
    }

    // Use column-aligned eigensystem in ascending-λ order for decisions + dump.
    let (eigenvalues_asc, eigenvectors_asc) = signed_eigensystem(&h_coarse);
    // Weak-mode labelling caps the floor at the v0.1 reference (PL ruling).
    let labelling_floor = noise_floor_raw.min(NF_REF_V01);
    let decision = select_freezes(
        &eigenvalues_asc,
        &eigenvectors_asc,
        candidates,
        labelling_floor,
    )?;

    let n = candidates.len();
    let mut frozen_set = vec![false; n];
    for name in &decision.frozen {
        if let Some(i) = candidates.iter().position(|c| c == name) {
            frozen_set[i] = true;
        }
    }
    let active: Vec<&'static str> = candidates
        .iter()
        .enumerate()
        .filter(|(i, _)| !frozen_set[*i])
        .map(|(_, n)| *n)
        .collect();

    let max_eig = decision.max_abs_eig;
    let min_abs = decision
        .eigenvalues_asc
        .iter()
        .map(|e| e.abs())
        .fold(f64::INFINITY, f64::min);
    let cond_before = max_eig / min_abs.max(1e-30);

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
                sub[(a, b)] = h_coarse[(idx_map[a], idx_map[b])];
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
    let report_h = build_hessian(samples, params, k, &report_names, coarse_frac);
    let report_eig = report_h.symmetric_eigen();
    let mut report_order: Vec<usize> = (0..report_names.len()).collect();
    report_order.sort_by(|&a, &b| {
        report_eig.eigenvalues[a]
            .partial_cmp(&report_eig.eigenvalues[b])
            .unwrap_or(std::cmp::Ordering::Equal)
    });
    let report_50_eigenvalues: Vec<f64> = report_order
        .iter()
        .map(|&i| report_eig.eigenvalues[i])
        .collect();
    let report_50_weak_eigenvectors: Vec<Value> = report_order
        .iter()
        .filter(|&&i| report_eig.eigenvalues[i].abs() < decision.noise_floor)
        .map(|&i| {
            let col = report_eig.eigenvectors.column(i);
            let comps: Vec<Value> = report_names
                .iter()
                .enumerate()
                .map(|(r, name)| json!({ "name": name, "loading": col[r] }))
                .collect();
            json!({
                "lambda": report_eig.eigenvalues[i],
                "loadings": comps,
            })
        })
        .collect();

    let (evals_fine, _) = signed_eigensystem(&h_fine);
    let dump_payload = if dump {
        Some(HessianDump {
            names: candidates.iter().map(|s| (*s).to_string()).collect(),
            step_coarse: f64::from(coarse_frac),
            step_fine: f64::from(fine_frac),
            coarse: h_coarse.clone(),
            fine: h_fine,
            eigenvalues_coarse: decision.eigenvalues_asc.clone(),
            eigenvalues_fine: evals_fine,
            eigenvectors_coarse: eigenvectors_asc,
            noise_floor: noise_floor_raw,
        })
    } else {
        None
    };

    let negative_evals: Vec<f64> = decision
        .eigenvalues_asc
        .iter()
        .copied()
        .filter(|&e| e < 0.0)
        .collect();

    Ok(GaugeResult {
        frozen: decision.frozen,
        eigenvalues: decision.eigenvalues_asc,
        negative_evals,
        most_negative5_top: decision.most_negative5_top,
        weak_modes: decision.weak,
        cond_before,
        cond_after,
        active,
        noise_floor: labelling_floor,
        noise_floor_raw,
        null_tol: decision.null_tol,
        max_abs_eig: decision.max_abs_eig,
        gauge_rule: GAUGE_RULE,
        n_negative: decision.n_negative,
        n_negative_above_floor: decision.n_negative_above_floor,
        fd_quality_fail,
        fd_step_used: coarse_frac,
        report_50_eigenvalues,
        report_50_weak_eigenvectors,
        dump: dump_payload,
    })
}

/// Serialise a dump to the JSON shape of §2.
pub fn dump_to_json(
    dump: &HessianDump,
    params_hash: &str,
    k: f64,
    n_rows: usize,
    hessian_sample_sha256: &str,
    subsample_label: &str,
    extras: Value,
) -> Value {
    let n = dump.names.len();
    let coarse: Vec<Vec<f64>> = (0..n)
        .map(|i| (0..n).map(|j| dump.coarse[(i, j)]).collect())
        .collect();
    let fine: Vec<Vec<f64>> = (0..n)
        .map(|i| (0..n).map(|j| dump.fine[(i, j)]).collect())
        .collect();
    // Column-per-mode
    let evecs: Vec<Vec<f64>> = (0..n)
        .map(|c| (0..n).map(|r| dump.eigenvectors_coarse[(r, c)]).collect())
        .collect();
    let mut obj = json!({
        "names": dump.names,
        "step_coarse": dump.step_coarse,
        "step_fine": dump.step_fine,
        "coarse": coarse,
        "fine": fine,
        "eigenvalues_coarse": dump.eigenvalues_coarse,
        "eigenvalues_fine": dump.eigenvalues_fine,
        "eigenvectors_coarse": evecs,
        "noise_floor": dump.noise_floor,
        "params_hash": params_hash,
        "k": k,
        "n_rows": n_rows,
        "hessian_sample_sha256": hessian_sample_sha256,
        "subsample": subsample_label,
    });
    if let Some(map) = extras.as_object() {
        let dest = obj.as_object_mut().unwrap();
        for (k, v) in map {
            dest.insert(k.clone(), v.clone());
        }
    }
    obj
}

/// Hessian eigenvalues at an arbitrary point (post-fit report).
pub fn eigenvalues_at(samples: &[Sample], params: &Params, k: f64, names: &[&str]) -> Vec<f64> {
    let h = build_hessian(samples, params, k, names, HESS_FD_FRAC);
    let (v, _) = signed_eigensystem(&h);
    v
}

/// Whether the raw FD floor forces a recompute at the 5e-3 step.
pub fn fd_quality_failed(noise_floor_raw: f64) -> bool {
    noise_floor_raw > 10.0 * NF_REF_V01
}

#[cfg(test)]
mod tests {
    use super::*;

    fn names3() -> [&'static str; 3] {
        ["chi", "alpha_n", "sigma_b"]
    }

    #[test]
    fn select_freezes_skips_chi_to_next_knob() {
        // One eigenvalue below cut; largest component is χ → pick alpha_n.
        let evals = vec![1e-12, 1.0, 2.0];
        let mut evecs = DMatrix::<f64>::zeros(3, 3);
        // mode 0: chi=0.9, alpha_n=0.4, sigma_b=0.1
        evecs[(0, 0)] = 0.9;
        evecs[(1, 0)] = 0.4;
        evecs[(2, 0)] = 0.1;
        evecs[(1, 1)] = 1.0;
        evecs[(2, 2)] = 1.0;
        let d = select_freezes(&evals, &evecs, &names3(), 1e-3).unwrap();
        assert_eq!(d.frozen, vec!["alpha_n".to_string()]);
        assert!(!d.frozen.iter().any(|n| n == "chi"));
        assert_eq!(d.gauge_rule, "v2.2");
        assert!((d.null_tol - 1e-6 * 2.0).abs() < 1e-18);
    }

    #[test]
    fn select_freezes_skips_theta_to_next_knob() {
        let names = ["theta_bat", "w_0", "g_0"];
        let evals = vec![1e-12, 1.0, 2.0];
        let mut evecs = DMatrix::<f64>::zeros(3, 3);
        evecs[(0, 0)] = 0.95;
        evecs[(1, 0)] = 0.3;
        evecs[(2, 0)] = 0.2;
        evecs[(1, 1)] = 1.0;
        evecs[(2, 2)] = 1.0;
        let d = select_freezes(&evals, &evecs, &names, 1e-3).unwrap();
        assert_eq!(d.frozen, vec!["w_0".to_string()]);
        assert!(!d.frozen.iter().any(|n| n.starts_with("theta_")));
    }

    #[test]
    fn select_freezes_errors_when_only_chi_remains() {
        let names = ["chi", "theta_bat", "theta_fr"];
        let evals = vec![1e-12, 1.0, 2.0];
        let mut evecs = DMatrix::<f64>::identity(3, 3);
        evecs[(0, 0)] = 1.0;
        let err = select_freezes(&evals, &evecs, &names, 1e-3).unwrap_err();
        assert!(err.contains("no eligible knob"), "{err}");
    }

    #[test]
    fn fd_quality_fail_threshold() {
        assert!(!fd_quality_failed(NF_REF_V01));
        assert!(!fd_quality_failed(10.0 * NF_REF_V01));
        assert!(fd_quality_failed(10.0 * NF_REF_V01 + 1e-12));
        assert!(fd_quality_failed(1.5e-3));
        assert!(!fd_quality_failed(1.0e-4));
    }

    #[test]
    fn null_tol_ignores_noise_floor() {
        let names = ["alpha_n", "w_0"];
        let evals = vec![1e-4, 1.0]; // 1e-4 > 1e-6*1.0, so not below cut
        let evecs = DMatrix::<f64>::identity(2, 2);
        // Even with a huge noise floor, null_tol is 1e-6*max.
        let d = select_freezes(&evals, &evecs, &names, 0.5).unwrap();
        assert!(d.frozen.is_empty());
        assert!((d.null_tol - 1e-6).abs() < 1e-18);
        // The 1e-4 mode is weak (between cut and floor).
        assert_eq!(d.weak.len(), 1);
        assert!((d.weak[0].lambda - 1e-4).abs() < 1e-18);
    }
}
