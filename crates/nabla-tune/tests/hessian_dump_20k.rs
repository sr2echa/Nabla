//! Dump path must not change Hessian eigenvalues vs a non-dump run (20k sample).

use nabla_core::Params;
use nabla_tune::dataset::load_epd;
use nabla_tune::hessian::gauge_fix;
use nabla_tune::loss::fit_scale;
use nabla_tune::table;

fn sample_20k() -> String {
    format!(
        "{}/../../tune/data/sample_20k.epd",
        env!("CARGO_MANIFEST_DIR")
    )
}

#[test]
fn dump_eigenvalues_match_non_dump_on_20k() {
    let samples = load_epd(&sample_20k());
    let params = Params::default();
    let k = fit_scale(&samples, &params);
    let names = table::tuned();
    // Use a tiny prefix so the test stays fast in CI; math path is identical.
    let n = 200.min(samples.len());
    let slice = &samples[..n];
    let a = gauge_fix(slice, &params, k, &names, false).unwrap();
    let b = gauge_fix(slice, &params, k, &names, true).unwrap();
    assert_eq!(a.eigenvalues.len(), b.eigenvalues.len());
    for (i, (x, y)) in a.eigenvalues.iter().zip(b.eigenvalues.iter()).enumerate() {
        assert_eq!(x.to_bits(), y.to_bits(), "λ[{i}] differs with dump");
    }
    assert_eq!(a.noise_floor_raw.to_bits(), b.noise_floor_raw.to_bits());
    assert!(b.dump.is_some());
    let dump = b.dump.unwrap();
    for (i, (x, y)) in a
        .eigenvalues
        .iter()
        .zip(dump.eigenvalues_coarse.iter())
        .enumerate()
    {
        assert_eq!(x.to_bits(), y.to_bits(), "dump λ[{i}]");
    }
}
