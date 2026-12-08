//! Acceptance tests for `Ablate_king_phi` (tuning plan §6.1).

mod common;

use nabla_core::board::flip_colors;
use nabla_core::{ABLATE_KING_PHI_BIT, EvalConfig, Params, Term, evaluate};
use shakmaty::fen::Fen;
use shakmaty::{CastlingMode, Chess};

fn parse(fen: &str) -> Chess {
    Fen::from_ascii(fen.as_bytes())
        .unwrap()
        .into_position(CastlingMode::Standard)
        .unwrap()
}

#[test]
fn king_phi_bit_is_outside_term_all() {
    for t in Term::ALL {
        assert_ne!(
            1u16 << (t as u16),
            ABLATE_KING_PHI_BIT,
            "Term::{} collides with ABLATE_KING_PHI_BIT",
            t.name()
        );
    }
    assert_eq!(ABLATE_KING_PHI_BIT, 1 << 9);
}

#[test]
fn king_phi_off_leaves_hash_and_defaults_unchanged() {
    // Switch is an eval-config bit; Params::default hash is independent of it.
    assert_eq!(Params::default().hash_hex(), "c3deee9880eb64dc");
    let mut cfg = EvalConfig::default();
    assert!(cfg.king_phi_enabled());
    cfg.set_king_phi_enabled(false);
    assert!(!cfg.king_phi_enabled());
    assert_eq!(cfg.disabled & ABLATE_KING_PHI_BIT, ABLATE_KING_PHI_BIT);
    assert_eq!(Params::default().hash_hex(), "c3deee9880eb64dc");
}

#[test]
fn king_phi_ablation_changes_only_when_enemy_phi_in_zone() {
    let p = Params::default();
    // Black queen adjacent to the White king: zone ΣΦ_enemy is large.
    let pressured = parse("4k3/4q3/8/8/8/8/8/4K3 w - - 0 1");
    // Kings alone with no other pieces: zone Φ_enemy is identically 0.
    let zero = parse("4k3/8/8/8/8/8/8/4K3 w - - 0 1");

    let on = EvalConfig {
        realisable_capture: false,
        disabled: 0,
    };
    let mut off = on;
    off.set_king_phi_enabled(false);

    let z_on = evaluate(&zero, &p, &on);
    let z_off = evaluate(&zero, &p, &off);
    assert_eq!(
        z_on.king, z_off.king,
        "zero-pressure position must be invariant under Ablate_king_phi"
    );
    for t in Term::ALL {
        if t != Term::King {
            assert_eq!(z_on.get(t), z_off.get(t));
        }
    }

    let p_on = evaluate(&pressured, &p, &on);
    let p_off = evaluate(&pressured, &p, &off);
    assert_ne!(
        p_on.king, p_off.king,
        "pressured position must change king term when Φ-enemy is dropped"
    );
    for t in Term::ALL {
        if t != Term::King {
            assert_eq!(
                p_on.get(t),
                p_off.get(t),
                "non-king term {} must be unchanged",
                t.name()
            );
        }
    }
}

#[test]
fn colour_antisymmetry_holds_with_king_phi_ablated() {
    let p = Params::default();
    let mut cfg = EvalConfig {
        realisable_capture: false,
        disabled: 0,
    };
    cfg.set_king_phi_enabled(false);
    let positions = common::random_positions(10, 40);
    assert!(positions.len() > 1_000);
    for pos in &positions {
        let a = evaluate(pos, &p, &cfg);
        let b = evaluate(&flip_colors(pos), &p, &cfg);
        for t in Term::ALL {
            assert_eq!(
                a.get(t),
                -b.get(t),
                "term {} with Ablate_king_phi",
                t.name()
            );
        }
        assert_eq!(a.total(), -b.total());
    }
}
