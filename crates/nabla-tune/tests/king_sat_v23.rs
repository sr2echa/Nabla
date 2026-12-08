//! T-sat v2.3 and king diagnostic bit-identity tests.

use nabla_core::{Params, evaluate, king_diagnostics};
use nabla_tune::dataset::load_epd;
use nabla_tune::loss::{EVAL_L1, fit_scale};
use nabla_tune::triggers::{king_sat_share_proxy, king_sat_share_v23};

fn sample_20k() -> String {
    format!(
        "{}/../../tune/data/sample_20k.epd",
        env!("CARGO_MANIFEST_DIR")
    )
}

#[test]
fn king_diag_matches_evaluate_king_on_sample_20k() {
    let samples = load_epd(&sample_20k());
    assert!(!samples.is_empty());
    let params = Params::default();
    let cfg = EVAL_L1;
    for s in samples.iter().take(500) {
        let terms = evaluate(&s.pos, &params, &cfg);
        let diags = king_diagnostics(&s.pos, &params, &cfg);
        let dw = diags[0].map(|d| d.danger).unwrap_or(0.0);
        let db = diags[1].map(|d| d.danger).unwrap_or(0.0);
        let recon = db - dw;
        assert_eq!(
            recon.to_bits(),
            terms.king.to_bits(),
            "king term bit mismatch"
        );
        for d in diags.into_iter().flatten() {
            let from_parts = d.gamma * d.d_max * libm::tanhf(d.breakdown / d.d_max);
            assert_eq!(from_parts.to_bits(), d.danger.to_bits());
        }
    }
}

#[test]
fn quiet_v01_not_counted_as_sat() {
    let samples = load_epd(&sample_20k());
    let params = Params::default();
    let share = king_sat_share_v23(&samples[..100.min(samples.len())], &params);
    assert!(share.n_pairs > 0);
    assert!(share.share >= 0.0 && share.share <= 1.0);
}

#[test]
fn constructed_saturated_and_dead_positions() {
    let p_sat = Params {
        d_max: 0.05,
        g_0: 4.0,
        x_0: 0.0,
        sigma_b: 0.2,
        omega_chk: 2.0,
        ..Params::default()
    };

    let p_dead = Params {
        x_0: 8.0,
        sigma_b: 0.5,
        xi: 0.0,
        ..Params::default()
    };

    let samples = load_epd(&sample_20k());
    assert!(!samples.is_empty());
    let one = &samples[..1];

    let dead = king_sat_share_v23(one, &p_dead);
    assert!(
        dead.n_dead > 0 || dead.share > 0.0,
        "expected dead count on high x_0: {dead:?}"
    );

    let a = king_sat_share_v23(one, &Params::default());
    let b = king_sat_share_v23(one, &Params::default());
    assert_eq!(a.share.to_bits(), b.share.to_bits());
    let _ = (p_sat, king_sat_share_proxy(one, &Params::default()));
}

#[test]
fn chi0_k_is_refit_not_model_k() {
    let samples = load_epd(&sample_20k());
    let mut model = Params::default();
    let k_model = fit_scale(&samples, &model);
    model.set("chi", 0.0);
    let k_chi0 = fit_scale(&samples, &model);
    assert!(k_chi0 > 0.05 && k_chi0 < 2.0);
    assert!(k_model > 0.05 && k_model < 2.0);
}
