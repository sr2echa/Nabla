//! Nabla core: ray-transport fields, an additive energy functional, and
//! energy-descent move selection.
//!
//! The specification lives in `docs/design/`:
//! `02-field-model.md` (fields and energy), `03-move-selection.md` (levels and
//! boundary conditions), and `04-strength-control.md` (Boltzmann policy).
//! Equation numbers in comments refer to those documents.

#![forbid(unsafe_code)]

pub mod board;
pub mod energy;
pub mod params;
pub mod policy;
pub mod see;
pub mod select;
pub mod snapshot;
pub mod transport;

pub use energy::{
    ABLATE_KING_PHI_BIT, EvalConfig, KingDiag, Term, Terms, evaluate, evaluate_with_fields,
    king_diagnostics,
};
pub use params::Params;
pub use select::{Candidate, Decision, Level, SearchConfig, decide};
pub use snapshot::{
    Outcome, Picture, is_quiet, outcome, picture, picture_with_config, turn_name, white_energy,
};
