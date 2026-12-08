//! Linear features for analytic (A) knobs via shared transport fields.

use nabla_core::transport::Fields;
use nabla_core::{Params, evaluate_with_fields};
use shakmaty::Chess;

use crate::loss::EVAL_L1;

/// Feature for a coefficient that is linear in $E$ given other knobs fixed:
/// $`E(w=1) - E(w=0)`$ with transport fields held constant.
pub fn linear_feature(pos: &Chess, params: &Params, name: &str, fields: &Fields) -> f32 {
    let mut p1 = params.clone();
    let mut p0 = params.clone();
    p1.set(name, 1.0);
    p0.set(name, 0.0);
    let e1 = evaluate_with_fields(pos, &p1, &EVAL_L1, fields).total();
    let e0 = evaluate_with_fields(pos, &p0, &EVAL_L1, fields).total();
    e1 - e0
}

/// Precompute one feature vector (A knobs only) for a position.
pub fn analytic_features(
    pos: &Chess,
    params: &Params,
    fields: &Fields,
    analytic_names: &[&str],
) -> Vec<f32> {
    analytic_names
        .iter()
        .map(|&name| linear_feature(pos, params, name, fields))
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use nabla_core::transport;
    use shakmaty::fen::Fen;
    use shakmaty::{CastlingMode, Position};

    #[test]
    fn tempo_feature_is_stm_sign() {
        let fen =
            Fen::from_ascii(b"rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1").unwrap();
        let pos: Chess = fen.into_position(CastlingMode::Standard).unwrap();
        let p = Params::default();
        let fields = transport::compute(pos.board(), &p);
        let feat = linear_feature(&pos, &p, "delta_tempo", &fields);
        // White to move: E_tempo = +delta_tempo, so feature = 1 - 0 = 1.
        assert!((feat - 1.0).abs() < 1e-6);
    }
}
