//! King safety, breakdown model $E_\text{king}$ (02 §5.5, Eqs. (17)–(19)).

use shakmaty::{Bitboard, Color, Piece, Role, attacks};

use super::{Ctx, softplus};
use crate::board::{PIECES, file_of, forward, idx, pieces, rank_of, rel_squares, square_at};

/// King zone $Z_c$: the king, its neighbours, and three squares two ranks ahead.
fn zone(c: Color, king: shakmaty::Square) -> Bitboard {
    let mut z = attacks::king_attacks(king).with(king);
    let (f, r) = (file_of(king), rank_of(king) + 2 * forward(c));
    for df in -1..=1 {
        if let Some(sq) = square_at(f + df, r) {
            z = z.with(sq);
        }
    }
    z
}

/// Pressure $P_c$ on king `c` (Eq. (17)).
///
/// With `Ablate_king_phi` (`ctx.king_phi_off`), the $\sum\Phi_\text{enemy}$ zone
/// sum is dropped; safe-check credit and shelter (outside this function) remain.
fn pressure(ctx: &Ctx, c: Color, king: shakmaty::Square) -> f32 {
    let mut p = 0.0;
    if !ctx.king_phi_off {
        for sq in rel_squares(c, zone(c, king)) {
            p += ctx.fields.influence(!c, sq);
        }
    }
    p + ctx.p.omega_chk * safe_checks(ctx, c, king) as f32
}

/// Number of safe checking squares against king `c` (02 §5.5).
fn safe_checks(ctx: &Ctx, c: Color, king: shakmaty::Square) -> usize {
    let occupied = ctx.board.occupied();
    let them = !c;
    let own_occ = ctx.board.by_color(them);
    let defended_any = ctx.fields.attacked[idx(c)];
    let defended_by_piece = ctx.fields.attacked_non_king[idx(c)];
    let supported = ctx.fields.attacked_twice[idx(them)];
    let safe = !own_occ & (!defended_any | (!defended_by_piece & supported));
    let mut squares = Bitboard::EMPTY;
    for role in PIECES {
        let piece = Piece { color: them, role };
        let checking = attacks::attacks(king, piece, occupied);
        let mut reach = Bitboard::EMPTY;
        for sq in pieces(ctx.board, them, role) {
            reach |= attacks::attacks(sq, piece, occupied);
        }
        squares |= checking & reach & safe;
    }
    squares.count()
}

/// Shelter $H_c$ (Eq. (18)).
fn shelter(ctx: &Ctx, c: Color, king: shakmaty::Square) -> f32 {
    let own_pawns = pieces(ctx.board, c, Role::Pawn);
    let (fk, rk) = (file_of(king), rank_of(king));
    let mut h = 0.0;
    for f in fk - 1..=fk + 1 {
        let mut w = 1.0;
        for k in 1..=3 {
            if let Some(sq) = square_at(f, rk + k * forward(c))
                && own_pawns.contains(sq)
            {
                h += w;
            }
            w *= ctx.p.nu_sh;
        }
    }
    h
}

/// Intermediate quantities of Eq. (19) for one side (diagnostic / T-sat).
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct DangerTerms {
    pub p: f32,
    pub h: f32,
    pub z: f32,
    pub breakdown: f32,
    pub gamma: f32,
}

impl DangerTerms {
    /// `gamma · D_max · tanh(breakdown / D_max)` — identical to [`danger`].
    pub fn danger_value(&self, d_max: f32) -> f32 {
        self.gamma * d_max * libm::tanhf(self.breakdown / d_max)
    }
}

/// Factorisation of [`danger`]: same float ops in the same order.
fn danger_terms(ctx: &Ctx, c: Color) -> Option<DangerTerms> {
    let king = ctx.board.king_of(c)?;
    let p = ctx.p;
    let them = !c;
    let queen = if pieces(ctx.board, them, Role::Queen).any() {
        1.0
    } else {
        0.0
    };
    let gamma = p.g_0 * (ctx.npm_mg[idx(them)] / p.npm_0()) * (1.0 + p.gamma_q * queen);
    let press = pressure(ctx, c, king);
    let shel = shelter(ctx, c, king);
    let z = (press - p.xi * shel - p.x_0) / p.sigma_b;
    let z_0 = -p.x_0 / p.sigma_b;
    let breakdown = p.sigma_b * (softplus(z) - softplus(z_0));
    Some(DangerTerms {
        p: press,
        h: shel,
        z,
        breakdown,
        gamma,
    })
}

/// Danger to king `c` (Eq. (19)): a softplus breakdown in the net pressure,
/// zeroed at no pressure and no shelter, and bounded by $D_\text{max}$.
fn danger(ctx: &Ctx, c: Color) -> f32 {
    let Some(terms) = danger_terms(ctx, c) else {
        return 0.0;
    };
    terms.danger_value(ctx.p.d_max)
}

pub(crate) fn energy(ctx: &Ctx) -> f32 {
    danger(ctx, Color::Black) - danger(ctx, Color::White)
}

/// Per-side king intermediates for T-sat / diagnostics (read-only).
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct KingDiag {
    pub p: f32,
    pub h: f32,
    pub z: f32,
    pub breakdown: f32,
    pub gamma: f32,
    pub d_max: f32,
    pub danger: f32,
}

pub(crate) fn diag_for(ctx: &Ctx, c: Color) -> Option<KingDiag> {
    let terms = danger_terms(ctx, c)?;
    Some(KingDiag {
        p: terms.p,
        h: terms.h,
        z: terms.z,
        breakdown: terms.breakdown,
        gamma: terms.gamma,
        d_max: ctx.p.d_max,
        danger: terms.danger_value(ctx.p.d_max),
    })
}
