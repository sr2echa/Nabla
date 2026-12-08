//! Gauge v2.2 unit tests (no Hessian build required).

use nabla_tune::hessian::select_freezes;
use nalgebra::DMatrix;
use serde_json::Value;

fn load_fixture() -> (Vec<String>, Vec<f64>, DMatrix<f64>, f64, f64) {
    let text = include_str!("fixtures/eigvecs_v0_1.json");
    let v: Value = serde_json::from_str(text).unwrap();
    let names: Vec<String> = v["names"]
        .as_array()
        .unwrap()
        .iter()
        .map(|x| x.as_str().unwrap().to_string())
        .collect();
    let evals: Vec<f64> = v["eigenvalues"]
        .as_array()
        .unwrap()
        .iter()
        .map(|x| x.as_f64().unwrap())
        .collect();
    let n = names.len();
    let cols = v["eigenvectors"].as_array().unwrap();
    let mut evecs = DMatrix::<f64>::zeros(n, n);
    for (c, col) in cols.iter().enumerate() {
        for (r, x) in col.as_array().unwrap().iter().enumerate() {
            evecs[(r, c)] = x.as_f64().unwrap();
        }
    }
    let noise = v["noise_floor"].as_f64().unwrap();
    let max_abs = v["max_abs"].as_f64().unwrap();
    (names, evals, evecs, noise, max_abs)
}

#[test]
fn fixture_v0_1_gauge_v22() {
    let (names_owned, evals, evecs, noise, max_abs) = load_fixture();
    let names: Vec<&str> = names_owned.iter().map(|s| s.as_str()).collect();
    let d = select_freezes(&evals, &evecs, &names, noise).unwrap();

    assert!(d.frozen.is_empty(), "frozen={:?}", d.frozen);
    let expect_tol = 1e-6 * 7.57885771564204e-2;
    assert!(
        (d.null_tol - expect_tol).abs() < 1e-18,
        "null_tol={} expect {}",
        d.null_tol,
        expect_tol
    );
    assert!((d.max_abs_eig - max_abs).abs() < 1e-15);

    let weak_lams: Vec<f64> = d.weak.iter().map(|w| w.lambda).collect();
    assert_eq!(d.weak.len(), 6, "weak={weak_lams:?}");
    let expect: [f64; 6] = [
        1.2862129912374404e-6,
        3.127497368934357e-6,
        5.1217119736611445e-6,
        0.00003205986003699729,
        0.00007686653675578413,
        -0.00010314636394936726,
    ];
    // Weak ordered by |λ|.
    let mut got: Vec<(f64, f64)> = weak_lams.iter().map(|&l| (l.abs(), l)).collect();
    got.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap());
    let mut exp: Vec<(f64, f64)> = expect.iter().map(|&l| (l.abs(), l)).collect();
    exp.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap());
    for (g, e) in got.iter().zip(exp.iter()) {
        assert!(
            (g.1 - e.1).abs() < 1e-15,
            "weak λ mismatch got={} expect={}",
            g.1,
            e.1
        );
    }

    let chi_mode = d
        .weak
        .iter()
        .find(|w| (w.lambda - 0.00007686653675578413).abs() < 1e-15)
        .expect("chi weak mode");
    assert_eq!(chi_mode.top5[0].0, "chi");
    assert!(
        (chi_mode.top5[0].1 - 0.902).abs() < 5e-3,
        "chi loading {}",
        chi_mode.top5[0].1
    );

    let om_mode = d
        .weak
        .iter()
        .find(|w| (w.lambda + 0.00010314636394936726).abs() < 1e-15)
        .expect("omega_chk weak mode");
    assert_eq!(om_mode.top5[0].0, "omega_chk");
    assert!(
        (om_mode.top5[0].1 + 0.781).abs() < 5e-3,
        "omega_chk loading {}",
        om_mode.top5[0].1
    );

    assert_eq!(d.n_negative, 8);
    assert_eq!(d.n_negative_above_floor, 7);
    assert_eq!(d.gauge_rule, "v2.2");
}
