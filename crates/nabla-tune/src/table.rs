//! Committed parameter table (`tune/params_table.csv`).

use std::path::{Path, PathBuf};
use std::sync::OnceLock;

use nabla_core::Params;

/// How the gradient of a tuned coefficient is obtained.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum GradKind {
    /// Exact linear feature via shared transport fields.
    Analytic,
    /// Central finite differences.
    FiniteDiff,
    /// Not differentiated (frozen / unused).
    None,
}

impl GradKind {
    fn parse(raw: &str) -> Self {
        match raw.trim() {
            "A" => GradKind::Analytic,
            "FD" => GradKind::FiniteDiff,
            "" => GradKind::None,
            other => panic!("unknown grad kind in params table: {other:?}"),
        }
    }
}

/// One row of `tune/params_table.csv`.
#[derive(Clone, Debug, PartialEq)]
pub struct ParamRow {
    pub name: String,
    pub group: String,
    /// `true` = status T (tuned candidate), `false` = F (always frozen).
    pub status: bool,
    pub grad: GradKind,
    pub floor: Option<f32>,
    pub stage_b: bool,
}

static TABLE: OnceLock<Vec<ParamRow>> = OnceLock::new();

fn default_csv_path() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../tune/params_table.csv")
        .canonicalize()
        .unwrap_or_else(|_| {
            Path::new(env!("CARGO_MANIFEST_DIR")).join("../../tune/params_table.csv")
        })
}

/// Load the committed table (cached).
pub fn load() -> &'static [ParamRow] {
    TABLE.get_or_init(|| load_from_path(&default_csv_path()))
}

/// Parse `params_table.csv` from an explicit path.
pub fn load_from_path(path: &Path) -> Vec<ParamRow> {
    let mut rdr =
        csv::Reader::from_path(path).unwrap_or_else(|e| panic!("open {}: {e}", path.display()));
    let mut rows = Vec::new();
    for rec in rdr.records() {
        let rec = rec.unwrap_or_else(|e| panic!("csv row: {e}"));
        let name = rec.get(0).unwrap_or("").trim().to_string();
        let group = rec.get(1).unwrap_or("").trim().to_string();
        let status = match rec.get(2).unwrap_or("").trim() {
            "T" => true,
            "F" => false,
            other => panic!("status must be T/F, got {other:?} for {name}"),
        };
        let grad = GradKind::parse(rec.get(3).unwrap_or(""));
        let floor = match rec.get(4).unwrap_or("").trim() {
            "" => None,
            s => Some(
                s.parse::<f32>()
                    .unwrap_or_else(|_| panic!("bad floor for {name}: {s}")),
            ),
        };
        let stage_b = matches!(rec.get(5).unwrap_or("").trim(), "Y" | "y" | "1" | "true");
        if status {
            assert!(
                matches!(grad, GradKind::Analytic | GradKind::FiniteDiff),
                "tuned row {name} must have grad A or FD"
            );
        } else {
            assert_eq!(
                grad,
                GradKind::None,
                "frozen row {name} must have empty grad"
            );
        }
        rows.push(ParamRow {
            name,
            group,
            status,
            grad,
            floor,
            stage_b,
        });
    }
    rows
}

/// Names with status T, in table order.
pub fn tuned() -> Vec<&'static str> {
    load()
        .iter()
        .filter(|r| r.status)
        .map(|r| stub_name(&r.name))
        .collect()
}

/// Names with status F, in table order.
pub fn frozen() -> Vec<&'static str> {
    load()
        .iter()
        .filter(|r| !r.status)
        .map(|r| stub_name(&r.name))
        .collect()
}

/// Tuned names with analytic gradients.
pub fn analytic() -> Vec<&'static str> {
    load()
        .iter()
        .filter(|r| r.status && r.grad == GradKind::Analytic)
        .map(|r| stub_name(&r.name))
        .collect()
}

/// Tuned names with finite-difference gradients.
pub fn finite_diff() -> Vec<&'static str> {
    load()
        .iter()
        .filter(|r| r.status && r.grad == GradKind::FiniteDiff)
        .map(|r| stub_name(&r.name))
        .collect()
}

/// Hard floor for `name`, if any.
pub fn floor(name: &str) -> Option<f32> {
    load().iter().find(|r| r.name == name).and_then(|r| r.floor)
}

/// Range width from [`Params::range`].
pub fn range_width(name: &str) -> f32 {
    let (lo, hi) = Params::range(name).expect("known param");
    (hi - lo).max(1e-6)
}

/// Prefer these when choosing which null-space parameter to freeze.
pub fn freeze_preference(name: &str) -> i32 {
    match name {
        "sigma_b" | "d_max" => 100,
        "g_0" => 50,
        _ => 0,
    }
}

/// Transport θ knobs (report-only block; never frozen by the T-block gauge).
pub fn theta_names() -> &'static [&'static str] {
    &["theta_bat", "theta_fr", "theta_en", "theta_ep"]
}

fn stub_name(name: &str) -> &'static str {
    Params::NAMES
        .iter()
        .copied()
        .find(|&n| n == name)
        .unwrap_or_else(|| panic!("params table name {name} not in Params::NAMES"))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeMap;

    #[test]
    fn params_table_matches_committed_spec() {
        let rows = load();
        assert_eq!(rows.len(), 57);
        assert_eq!(Params::NAMES.len(), 57);
        for (i, name) in Params::NAMES.iter().enumerate() {
            assert_eq!(
                rows[i].name.as_str(),
                *name,
                "row {i}: table name {} vs Params::NAMES {name}",
                rows[i].name
            );
        }

        let n_t = rows.iter().filter(|r| r.status).count();
        let n_f = rows.iter().filter(|r| !r.status).count();
        assert_eq!((n_t, n_f), (46, 11));

        let n_a = rows.iter().filter(|r| r.grad == GradKind::Analytic).count();
        let n_fd = rows
            .iter()
            .filter(|r| r.grad == GradKind::FiniteDiff)
            .count();
        assert_eq!((n_a, n_fd), (21, 25));

        let mut floors = BTreeMap::new();
        for r in rows {
            if let Some(f) = r.floor {
                floors.insert(r.name.as_str(), f);
            }
        }
        let expected: BTreeMap<&str, f32> = [
            ("alpha_p", 0.25),
            ("alpha_n", 0.25),
            ("alpha_b", 0.25),
            ("alpha_r", 0.25),
            ("alpha_q", 0.25),
            ("alpha_k", 0.25),
            ("chi", 0.10),
            ("w_0", 0.005),
            ("w_c", 0.02),
            ("g_0", 0.2),
        ]
        .into_iter()
        .collect();
        assert_eq!(floors.len(), expected.len());
        for (k, v) in &expected {
            let got = floors
                .get(k)
                .copied()
                .unwrap_or_else(|| panic!("missing floor {k}"));
            assert_eq!(got, *v, "floor {k}");
        }

        // Group labels must match the CSV (spot-check + full equality to file).
        let from_file = load_from_path(&default_csv_path());
        assert_eq!(rows, &from_file[..]);
        let groups: BTreeMap<&str, &str> = rows
            .iter()
            .map(|r| (r.name.as_str(), r.group.as_str()))
            .collect();
        assert_eq!(groups["m_n_mg"], "mat");
        assert_eq!(groups["alpha_p"], "transport");
        assert_eq!(groups["mu_n"], "flux");
        assert_eq!(groups["w_0"], "terr");
        assert_eq!(groups["beta_1"], "ex");
        assert_eq!(groups["g_0"], "king");
        assert_eq!(groups["g_n"], "trop");
        assert_eq!(groups["h_max_mg"], "pawn");
        assert_eq!(groups["zeta_1"], "conf");
        assert_eq!(groups["delta_tempo"], "tempo");
    }
}
