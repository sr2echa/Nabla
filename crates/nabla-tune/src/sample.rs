//! Seeded gradient / Hessian subsample: `splitmix64-pfy-v1`.

use sha2::{Digest, Sha256};

/// Algorithm id recorded in every subsample JSON block.
pub const ALGORITHM: &str = "splitmix64-pfy-v1";

/// Default seed for Stage A (plan / pin23).
pub const DEFAULT_SEED: u64 = 20261208;

/// Reference index sha256 for seed=20261208, N=899_984, m=100_000.
pub const REF_INDEX_SHA256: &str =
    "8acd29267fed7680321e4cf8431dec2254100dce415d85f1c0a7e456f5dff7ec";

/// SplitMix64 next-state / output (wrapping arithmetic).
#[inline]
pub fn splitmix64_next(state: &mut u64) -> u64 {
    *state = state.wrapping_add(0x9E3779B97F4A7C15);
    let mut z = *state;
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D049BB133111EB);
    z ^ (z >> 31)
}

/// Partial Fisher–Yates of length `m` over `0..n`, then sort ascending (file order).
pub fn sample_indices(seed: u64, n: usize, m: usize) -> Vec<usize> {
    assert!(m <= n, "sample size {m} exceeds pool {n}");
    if m == 0 {
        return Vec::new();
    }
    if m == n {
        return (0..n).collect();
    }
    let mut state = seed;
    let mut idx: Vec<usize> = (0..n).collect();
    for i in 0..m {
        let r = splitmix64_next(&mut state);
        let rem = (n - i) as u128;
        let j = i + ((r as u128 * rem) >> 64) as usize;
        idx.swap(i, j);
    }
    let mut sample = idx[..m].to_vec();
    sample.sort_unstable();
    sample
}

/// SHA-256 of little-endian u64 indices (hex lowercase).
pub fn index_sha256(indices: &[usize]) -> String {
    let mut hasher = Sha256::new();
    for &x in indices {
        hasher.update((x as u64).to_le_bytes());
    }
    hex::encode(hasher.finalize())
}

/// SHA-256 of the raw EPD row bytes (including trailing newlines) for selected indices.
pub fn rows_sha256(raw_lines: &[u8], line_offsets: &[(usize, usize)], indices: &[usize]) -> String {
    let mut hasher = Sha256::new();
    for &i in indices {
        let (start, end) = line_offsets[i];
        hasher.update(&raw_lines[start..end]);
    }
    hex::encode(hasher.finalize())
}

/// Metadata written into fit / gradcheck / hessian JSON.
#[derive(Clone, Debug)]
pub struct GradSubsampleMeta {
    pub mode: &'static str,
    pub seed: u64,
    pub algorithm: &'static str,
    pub n_pool: usize,
    pub n_sample: usize,
    pub index_sha256: String,
    pub mean_label: f64,
    pub n_games: usize,
    pub pool: Option<&'static str>,
}

impl GradSubsampleMeta {
    pub fn to_json(&self) -> serde_json::Value {
        let mut obj = serde_json::json!({
            "mode": self.mode,
            "seed": self.seed,
            "algorithm": self.algorithm,
            "n_pool": self.n_pool,
            "n_sample": self.n_sample,
            "index_sha256": self.index_sha256,
            "mean_label": self.mean_label,
            "n_games": self.n_games,
        });
        if let Some(pool) = self.pool {
            obj.as_object_mut()
                .unwrap()
                .insert("pool".into(), serde_json::json!(pool));
        }
        obj
    }
}

/// Build a seeded subsample of `samples` (pool) and its metadata.
pub fn take_seeded_sample(
    pool: &[crate::loss::Sample],
    seed: u64,
    n_sample: usize,
) -> (Vec<&crate::loss::Sample>, GradSubsampleMeta, Vec<usize>) {
    let n_pool = pool.len();
    let m = n_sample.min(n_pool);
    let indices = sample_indices(seed, n_pool, m);
    let sha = index_sha256(&indices);
    if seed == DEFAULT_SEED && n_pool == 899_984 && m == 100_000 && sha != REF_INDEX_SHA256 {
        panic!("index_sha256 mismatch for standard case: got {sha}, expected {REF_INDEX_SHA256}");
    }
    let mut games = std::collections::HashSet::new();
    let mut label_sum = 0.0f64;
    let mut refs = Vec::with_capacity(m);
    for &i in &indices {
        let s = &pool[i];
        label_sum += f64::from(s.result);
        if let Some(ref g) = s.game_id {
            games.insert(g.as_str());
        }
        refs.push(s);
    }
    let meta = GradSubsampleMeta {
        mode: "seeded",
        seed,
        algorithm: ALGORITHM,
        n_pool,
        n_sample: m,
        index_sha256: sha,
        mean_label: if m == 0 { 0.0 } else { label_sum / m as f64 },
        n_games: games.len(),
        pool: None,
    };
    (refs, meta, indices)
}

/// Materialise owned samples from indices into a contiguous `Vec`.
pub fn materialize_sample(
    pool: &[crate::loss::Sample],
    indices: &[usize],
) -> Vec<crate::loss::Sample> {
    indices
        .iter()
        .map(|&i| crate::loss::Sample {
            pos: pool[i].pos.clone(),
            result: pool[i].result,
            game_id: pool[i].game_id.clone(),
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reference_index_hash_standard_case() {
        let idx = sample_indices(DEFAULT_SEED, 899_984, 100_000);
        assert_eq!(idx.len(), 100_000);
        assert_eq!(&idx[..5], &[14, 34, 37, 45, 47]);
        assert_eq!(index_sha256(&idx), REF_INDEX_SHA256);
    }

    #[test]
    fn small_case_deterministic() {
        let a = sample_indices(42, 1000, 100);
        let b = sample_indices(42, 1000, 100);
        assert_eq!(a, b);
        assert_eq!(a.len(), 100);
        assert!(a.windows(2).all(|w| w[0] < w[1]));
        let c = sample_indices(43, 1000, 100);
        assert_ne!(index_sha256(&a), index_sha256(&c));
    }

    #[test]
    fn python_cross_check_small() {
        // Cross-check against the plan's Python for N=1000, m=100, seed=7.
        let rust = sample_indices(7, 1000, 100);
        let py = python_sample(7, 1000, 100);
        assert_eq!(rust, py);
        assert_eq!(index_sha256(&rust), python_index_sha256(&py));
    }

    fn python_sample(seed: u64, n: usize, m: usize) -> Vec<usize> {
        // Inline the same algorithm (already the Rust one); additionally spawn Python.
        let out = std::process::Command::new("python3")
            .args([
                "-c",
                &format!(
                    r#"
import hashlib, struct
M = (1 << 64) - 1
def sm(state):
    state = (state + 0x9E3779B97F4A7C15) & M
    z = state
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & M
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & M
    return state, (z ^ (z >> 31))
def sample(seed, N, m):
    st = seed; idx = list(range(N))
    for i in range(m):
        st, r = sm(st)
        j = i + ((r * (N - i)) >> 64)
        idx[i], idx[j] = idx[j], idx[i]
    return sorted(idx[:m])
print(','.join(map(str, sample({seed}, {n}, {m}))))
"#
                ),
            ])
            .output()
            .expect("python3");
        assert!(
            out.status.success(),
            "python failed: {}",
            String::from_utf8_lossy(&out.stderr)
        );
        let s = String::from_utf8_lossy(&out.stdout);
        s.trim()
            .split(',')
            .filter(|x| !x.is_empty())
            .map(|x| x.parse().unwrap())
            .collect()
    }

    fn python_index_sha256(idx: &[usize]) -> String {
        let out = std::process::Command::new("python3")
            .args([
                "-c",
                &format!(
                    r#"
import hashlib, struct
idx=[{}]
print(hashlib.sha256(b''.join(struct.pack('<Q', x) for x in idx)).hexdigest())
"#,
                    idx.iter()
                        .map(|x| x.to_string())
                        .collect::<Vec<_>>()
                        .join(",")
                ),
            ])
            .output()
            .expect("python3");
        String::from_utf8_lossy(&out.stdout).trim().to_string()
    }
}
