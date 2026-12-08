//! Pin23 CLI / policy tests (no full Hessian).

use std::process::Command;

fn bin() -> Command {
    let mut c = Command::new(env!("CARGO_BIN_EXE_nabla-tune"));
    c.env_remove("RUSTFLAGS");
    // Binary resolves relative paths from the workspace root.
    c.current_dir(concat!(env!("CARGO_MANIFEST_DIR"), "/../.."));
    c
}

#[test]
fn every_subcommand_except_final_report_rejects_test() {
    let cmds = [
        "hessian",
        "fit",
        "polish",
        "krefit",
        "readouts",
        "lossgrad",
        "gradcheck",
        "dump-defaults",
        "gradient-gate",
        "check-numerics",
    ];
    for cmd in cmds {
        let out = bin()
            .args([
                cmd,
                "--test",
                "tune/data/test.epd",
                "--train",
                "tune/data/sample_20k.epd",
            ])
            .output()
            .unwrap();
        assert!(
            !out.status.success(),
            "{cmd} should reject --test; stderr={}",
            String::from_utf8_lossy(&out.stderr)
        );
        let err = String::from_utf8_lossy(&out.stderr);
        assert!(
            err.contains("--test") || err.contains("barred"),
            "{cmd} stderr={err}"
        );
    }
}

#[test]
fn fit_rejects_old_freezes_without_gauge_rule() {
    // load_freezes panics without gauge_rule v2.2 — surface as non-zero / panic abort.
    let out = bin()
        .args([
            "fit",
            "--init",
            "tune/configs/v0_1_params.json",
            "--freezes",
            "tune/freezes_v0_1.json",
            "--train",
            "tune/data/sample_20k.epd",
            "--val",
            "tune/data/sample_20k.epd",
            "--rho",
            "1e-4",
            "--max-iters",
            "1",
            "--grad-subsample",
            "100",
            "--subsample",
            "100",
        ])
        .output()
        .unwrap();
    assert!(
        !out.status.success(),
        "old freezes should be rejected; stdout={} stderr={}",
        String::from_utf8_lossy(&out.stdout),
        String::from_utf8_lossy(&out.stderr)
    );
}
