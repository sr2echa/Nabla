//! Wall/CPU timing and µs/eval accounting for fan-out job JSON.

use serde_json::{Value, json};
use std::time::{Duration, Instant};

/// Linux `/proc` reports times in clock ticks; CLK_TCK is 100 on glibc Linux.
const CLK_TCK: f64 = 100.0;

/// Process CPU time (user + system) in seconds, if available.
pub fn cpu_seconds() -> Option<f64> {
    let Ok(stat) = std::fs::read_to_string("/proc/self/stat") else {
        return None;
    };
    // After comm (which may contain spaces inside parentheses), fields are
    // space-separated. utime/stime are fields 14/15 of the whole record
    // (1-indexed), i.e. indices after splitting on ") ".
    let rest = stat.rsplit_once(") ").map(|(_, r)| r)?;
    let parts: Vec<&str> = rest.split_whitespace().collect();
    // After ") ", field 1 is state; utime is field 12, stime field 13 (0-indexed 11/12).
    if parts.len() < 13 {
        return None;
    }
    let utime: f64 = parts[11].parse().ok()?;
    let stime: f64 = parts[12].parse().ok()?;
    Some((utime + stime) / CLK_TCK)
}

pub fn nproc() -> usize {
    std::thread::available_parallelism()
        .map(|n| n.get())
        .unwrap_or(1)
}

pub fn rayon_threads() -> usize {
    std::env::var("RAYON_NUM_THREADS")
        .ok()
        .and_then(|s| s.parse().ok())
        .unwrap_or_else(nproc)
}

#[derive(Clone, Debug)]
pub struct Stopwatch {
    wall0: Instant,
    cpu0: Option<f64>,
}

impl Stopwatch {
    pub fn start() -> Self {
        Self {
            wall0: Instant::now(),
            cpu0: cpu_seconds(),
        }
    }

    pub fn elapsed(&self) -> Timing {
        let wall = self.wall0.elapsed();
        let cpu = match (self.cpu0, cpu_seconds()) {
            (Some(a), Some(b)) => Some((b - a).max(0.0)),
            _ => None,
        };
        Timing { wall, cpu_s: cpu }
    }
}

#[derive(Clone, Debug)]
pub struct Timing {
    pub wall: Duration,
    pub cpu_s: Option<f64>,
}

impl Timing {
    pub fn wall_s(&self) -> f64 {
        self.wall.as_secs_f64()
    }

    pub fn to_json(&self, n_evals: u64) -> Value {
        let wall_s = self.wall_s();
        let us_per_eval = if n_evals > 0 {
            (wall_s * 1e6) / n_evals as f64
        } else {
            f64::NAN
        };
        json!({
            "wall_s": wall_s,
            "cpu_s": self.cpu_s,
            "threads": rayon_threads(),
            "nproc": nproc(),
            "n_evals": n_evals,
            "us_per_eval": us_per_eval,
        })
    }
}
