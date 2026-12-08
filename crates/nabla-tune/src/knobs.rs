//! Declared Texel Stage-A tuned / frozen coefficient tables.

/// Candidate coefficients for Stage-A Texel (explicit list from the tuning brief).
/// Count is 47 (= 57 − 10 always-frozen); Hessian gauge-fixing may freeze more.
pub const CANDIDATE: &[&str] = &[
    "m_n_mg",
    "m_n_eg",
    "m_b_mg",
    "m_b_eg",
    "m_r_mg",
    "m_r_eg",
    "m_q_mg",
    "m_q_eg",
    "alpha_p",
    "alpha_n",
    "alpha_b",
    "alpha_r",
    "alpha_q",
    "alpha_k",
    "lambda",
    "chi",
    "mu_n",
    "mu_b",
    "mu_r",
    "mu_q",
    "w_0",
    "w_c",
    "beta_2",
    "g_0",
    "gamma_q",
    "x_0",
    "sigma_b",
    "d_max",
    "xi",
    "nu_sh",
    "omega_chk",
    "g_n",
    "g_b",
    "g_r",
    "g_q",
    "a_s",
    "g_k",
    "h_max_mg",
    "h_max_eg",
    "b_rho",
    "eps_blk",
    "u_bonus",
    "eps_k",
    "psi_b",
    "psi_i",
    "psi_d",
    "delta_tempo",
];

/// Always frozen for Stage A (plus the four fixed consts and the SEE vector).
pub const ALWAYS_FROZEN: &[&str] = &[
    "beta_1", // L0-only; L1/L2 stand-pat uses realisable_capture=false
    "theta_bat",
    "theta_fr",
    "theta_en",
    "theta_ep", // keep physical ordering
    "theta_pp", // = 1.0
    "zeta_1",
    "zeta_2",
    "delta_0",
    "delta_s",
];

/// Hard floors applied after range projection.
pub fn hard_floor(name: &str) -> Option<f32> {
    match name {
        "chi" => Some(0.10),
        "alpha_p" | "alpha_n" | "alpha_b" | "alpha_r" | "alpha_q" | "alpha_k" => Some(0.25),
        "w_c" => Some(0.02),
        "g_0" => Some(0.2),
        _ => None,
    }
}

/// Prefer these when choosing which null-space parameter to freeze.
pub fn freeze_preference(name: &str) -> i32 {
    match name {
        "sigma_b" | "d_max" => 100,
        "g_0" => 50,
        "alpha_p" => -100, // do not freeze unless Hessian forces it (sole option)
        _ => 0,
    }
}

pub fn range_width(name: &str) -> f32 {
    let (lo, hi) = nabla_core::Params::range(name).expect("known param");
    (hi - lo).max(1e-6)
}
