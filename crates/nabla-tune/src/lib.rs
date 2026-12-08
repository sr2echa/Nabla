//! Texel tuner library (plan v2.3 / pin23): table-driven knobs, f64 Brier loss,
//! analytic/FD gradients, Hessian gauge-fixing, and Adam.

pub mod adam;
pub mod dataset;
pub mod features;
pub mod grad;
pub mod gradcheck;
pub mod hessian;
pub mod loss;
pub mod params_io;
pub mod sample;
pub mod table;
pub mod timing;
pub mod triggers;
