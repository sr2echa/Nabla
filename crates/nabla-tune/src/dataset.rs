//! Dataset materialisation: quiet filter, Zobrist dedupe, game split, suite.

use std::collections::{HashMap, HashSet};
use std::fs::{self, File};
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};

use nabla_core::board::{self, hash};
use nabla_core::select::qsearch_eval;
use nabla_core::{Params, evaluate};
use rayon::prelude::*;
use serde_json::{Value, json};
use shakmaty::fen::Fen;
use shakmaty::{CastlingMode, Chess, Position};

use crate::loss::{EVAL_L1, Sample};

pub const DEFAULT_SUITE_SIZE: usize = 1000;
pub const DEFAULT_SUITE_SEED: u64 = 20261208;

pub fn is_truly_quiet(pos: &Chess, params: &Params) -> bool {
    if pos.is_check() {
        return false;
    }
    let static_w = evaluate(pos, params, &EVAL_L1).total();
    let q_w = qsearch_eval(pos, params);
    (static_w - q_w).abs() < 1e-4
}

struct Cand {
    fen: String,
    result: f32,
    game_id: String,
    zobrist: u64,
    phi: f32,
}

/// Default path to committed exclusion FENs (relative to this crate).
pub fn default_exclusions_path() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../../tune/data/exclusion_fens.txt")
}

/// Load FENs (one per line, optional `; …` suffix) and return their Zobrist keys.
pub fn load_exclusion_zobrist(path: &Path) -> HashSet<u64> {
    let text = fs::read_to_string(path).unwrap_or_else(|e| {
        panic!("read exclusions {}: {e}", path.display());
    });
    let mut out = HashSet::new();
    for line in text.lines() {
        let trimmed = line.trim();
        if trimmed.is_empty() || trimmed.starts_with('#') {
            continue;
        }
        let fen_part = trimmed.split(';').next().unwrap_or("").trim();
        let Ok(fen) = Fen::from_ascii(fen_part.as_bytes()) else {
            continue;
        };
        let Ok(pos) = fen.into_position::<Chess>(CastlingMode::Standard) else {
            continue;
        };
        out.insert(hash(&pos));
    }
    out
}

/// Load a frozen labelled EPD (`fen; result[; game_id…]`). Does **not** re-filter quietness.
pub fn load_epd(path: &str) -> Vec<Sample> {
    let text = fs::read_to_string(path).unwrap_or_else(|e| panic!("read {path}: {e}"));
    let mut out = Vec::new();
    for line in text.lines() {
        let trimmed = line.trim();
        if trimmed.is_empty() || trimmed.starts_with('#') {
            continue;
        }
        let parts: Vec<&str> = trimmed.split(';').collect();
        if parts.is_empty() {
            continue;
        }
        let fen_part = parts[0];
        let Some(result) = parts.get(1).and_then(|p| parse_result(p)) else {
            continue;
        };
        let game_id = parts
            .get(2)
            .map(|s| s.trim().to_string())
            .filter(|s| !s.is_empty());
        let Ok(fen) = Fen::from_ascii(fen_part.trim().as_bytes()) else {
            continue;
        };
        let Ok(pos) = fen.into_position::<Chess>(CastlingMode::Standard) else {
            continue;
        };
        out.push(Sample {
            pos,
            result,
            game_id,
        });
    }
    out
}

/// Load a decision-suite EPD: `fen` or `fen; result[; game_id]`.
pub fn load_suite_epd(path: &Path) -> Vec<Sample> {
    let text = fs::read_to_string(path).unwrap_or_else(|e| {
        panic!("read suite {}: {e}", path.display());
    });
    let mut out = Vec::new();
    for line in text.lines() {
        let trimmed = line.trim();
        if trimmed.is_empty() || trimmed.starts_with('#') {
            continue;
        }
        let parts: Vec<&str> = trimmed.split(';').collect();
        let fen_part = parts[0].trim();
        let result = parts.get(1).and_then(|p| parse_result(p)).unwrap_or(0.5);
        let game_id = parts
            .get(2)
            .map(|s| s.trim().to_string())
            .filter(|s| !s.is_empty());
        let Ok(fen) = Fen::from_ascii(fen_part.as_bytes()) else {
            continue;
        };
        let Ok(pos) = fen.into_position::<Chess>(CastlingMode::Standard) else {
            continue;
        };
        out.push(Sample {
            pos,
            result,
            game_id,
        });
    }
    out
}

/// Load `train.epd` / `val.epd` / `test.epd` from a suite directory.
pub fn load_suite(dir: &Path) -> (Vec<Sample>, Vec<Sample>, Vec<Sample>) {
    let train = load_epd(dir.join("train.epd").to_str().expect("utf8 path"));
    let val = load_epd(dir.join("val.epd").to_str().expect("utf8 path"));
    let test_path = dir.join("test.epd");
    let test = if test_path.exists() {
        load_epd(test_path.to_str().expect("utf8 path"))
    } else {
        Vec::new()
    };
    (train, val, test)
}

pub fn parse_result(raw: &str) -> Option<f32> {
    let token = raw.trim().trim_matches('"');
    match token {
        "1.0" | "1" | "1-0" => Some(1.0),
        "0.5" | "1/2-1/2" => Some(0.5),
        "0.0" | "0" | "0-1" => Some(0.0),
        _ => token
            .parse::<f32>()
            .ok()
            .filter(|v| (0.0..=1.0).contains(v)),
    }
}

/// Deterministic split of game ids: 90% train / 5% val / 5% test.
fn split_games(
    game_ids: &[String],
    seed: u64,
) -> (HashSet<String>, HashSet<String>, HashSet<String>) {
    let mut ids = game_ids.to_vec();
    ids.sort();
    ids.dedup();
    let mut state = seed | 1;
    let mut rnd = || {
        state ^= state << 13;
        state ^= state >> 7;
        state ^= state << 17;
        state
    };
    for i in (1..ids.len()).rev() {
        let j = (rnd() as usize) % (i + 1);
        ids.swap(i, j);
    }
    let n = ids.len();
    let n_train = (n as f64 * 0.90).round() as usize;
    let n_val = (n as f64 * 0.05).round() as usize;
    let train: HashSet<_> = ids[..n_train].iter().cloned().collect();
    let val: HashSet<_> = ids[n_train..n_train + n_val].iter().cloned().collect();
    let test: HashSet<_> = ids[n_train + n_val..].iter().cloned().collect();
    (train, val, test)
}

fn write_epd(path: &Path, rows: &[(String, f32, String)]) {
    let mut f = File::create(path).expect("create epd");
    for (fen, r, gid) in rows {
        if gid.is_empty() {
            writeln!(f, "{fen}; {r}").expect("write");
        } else {
            writeln!(f, "{fen}; {r}; {gid}").expect("write");
        }
    }
}

fn write_suite_epd(path: &Path, rows: &[(String, f32)]) {
    let mut f = File::create(path).expect("create suite epd");
    for (fen, r) in rows {
        writeln!(f, "{fen}; {r}").expect("write");
    }
}

fn wdl_balance(rows: &[(String, f32, String)]) -> Value {
    let mut w = 0usize;
    let mut d = 0usize;
    let mut l = 0usize;
    for (_, r, _) in rows {
        if (*r - 1.0).abs() < 1e-6 {
            w += 1;
        } else if (*r - 0.5).abs() < 1e-6 {
            d += 1;
        } else {
            l += 1;
        }
    }
    json!({ "W": w, "D": d, "L": l, "n": rows.len() })
}

fn phi_buckets(phis: &[f32]) -> Value {
    let mut b = [0usize; 4];
    for &p in phis {
        let idx = if p < 0.25 {
            0
        } else if p < 0.5 {
            1
        } else if p < 0.75 {
            2
        } else {
            3
        };
        b[idx] += 1;
    }
    json!({
        "[0,.25)": b[0],
        "[.25,.5)": b[1],
        "[.5,.75)": b[2],
        "[.75,1]": b[3],
    })
}

fn xorshift(state: &mut u64) -> u64 {
    let mut x = *state;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    *state = x;
    x
}

/// Sample `n` indices without replacement (or all if fewer), deterministic.
fn sample_indices(n_pool: usize, n: usize, seed: u64) -> Vec<usize> {
    let mut idxs: Vec<usize> = (0..n_pool).collect();
    let mut state = seed | 1;
    for i in (1..idxs.len()).rev() {
        let j = (xorshift(&mut state) as usize) % (i + 1);
        idxs.swap(i, j);
    }
    idxs.truncate(n.min(n_pool));
    idxs
}

struct DedupAcc {
    fen: String,
    game_id: String,
    zobrist: u64,
    phi: f32,
    sum_result: f32,
    count: u32,
}

/// Global Zobrist dedupe: mean label, first `game_id` in file order.
fn dedupe_mean(quiet: Vec<Cand>) -> Vec<Cand> {
    let mut order: Vec<u64> = Vec::new();
    let mut map: HashMap<u64, DedupAcc> = HashMap::new();
    for c in quiet {
        if let Some(acc) = map.get_mut(&c.zobrist) {
            acc.sum_result += c.result;
            acc.count += 1;
        } else {
            order.push(c.zobrist);
            map.insert(
                c.zobrist,
                DedupAcc {
                    fen: c.fen,
                    game_id: c.game_id,
                    zobrist: c.zobrist,
                    phi: c.phi,
                    sum_result: c.result,
                    count: 1,
                },
            );
        }
    }
    order
        .into_iter()
        .map(|z| {
            let a = map.remove(&z).expect("dedupe key");
            Cand {
                fen: a.fen,
                result: a.sum_result / a.count as f32,
                game_id: a.game_id,
                zobrist: a.zobrist,
                phi: a.phi,
            }
        })
        .collect()
}

fn load_suite_pool(path: &Path) -> Vec<(String, f32, String)> {
    let file =
        File::open(path).unwrap_or_else(|e| panic!("open suite pool {}: {e}", path.display()));
    let reader = BufReader::new(file);
    let mut out = Vec::new();
    for line in reader.lines().map_while(Result::ok) {
        let trimmed = line.trim();
        if trimmed.is_empty() || trimmed.starts_with('#') {
            continue;
        }
        let parts: Vec<&str> = trimmed.split(';').collect();
        if parts.len() < 3 {
            continue;
        }
        let fen = parts[0].trim().to_string();
        let Some(result) = parse_result(parts[1]) else {
            continue;
        };
        let game_id = parts[2].trim().to_string();
        if fen.is_empty() || game_id.is_empty() {
            continue;
        }
        out.push((fen, result, game_id));
    }
    out
}

fn build_suite_1k(
    out_dir: &Path,
    val: &[(String, f32, String)],
    val_g: &HashSet<String>,
    suite_pool: Option<&Path>,
    suite_size: usize,
) -> Value {
    let suite_path = out_dir.join("suite_1k.epd");
    if let Some(pool_path) = suite_pool {
        let pool = load_suite_pool(pool_path);
        let filtered: Vec<(String, f32)> = pool
            .into_iter()
            .filter(|(_, _, gid)| val_g.contains(gid))
            .map(|(fen, r, _)| (fen, r))
            .collect();
        let idxs = sample_indices(filtered.len(), suite_size, DEFAULT_SUITE_SEED);
        let rows: Vec<(String, f32)> = idxs.iter().map(|&i| filtered[i].clone()).collect();
        write_suite_epd(&suite_path, &rows);
        json!({
            "path": suite_path.display().to_string(),
            "n": rows.len(),
            "requested": suite_size,
            "pool": pool_path.display().to_string(),
            "pool_in_val_games": filtered.len(),
            "source": "suite_pool",
            "seed": DEFAULT_SUITE_SEED,
            "stopgap": false,
        })
    } else {
        // Stopgap: sample from val quiet EPDs.
        let idxs = sample_indices(val.len(), suite_size, DEFAULT_SUITE_SEED);
        let rows: Vec<(String, f32)> = idxs.iter().map(|&i| (val[i].0.clone(), val[i].1)).collect();
        write_suite_epd(&suite_path, &rows);
        json!({
            "path": suite_path.display().to_string(),
            "n": rows.len(),
            "requested": suite_size,
            "source": "val_quiet_stopgap",
            "seed": DEFAULT_SUITE_SEED,
            "stopgap": true,
            "note": "suite sampled from quiet val EPDs; provide --suite-pool for midgame non-quiet positions",
        })
    }
}

pub fn materialize_dataset(
    candidates_path: &Path,
    out_dir: &Path,
    seed: u64,
    target_quiet: usize,
    exclusions_path: Option<&Path>,
    suite_pool: Option<&Path>,
    suite_size: usize,
) -> Value {
    let params = Params::default();
    let excl_path = exclusions_path
        .map(Path::to_path_buf)
        .filter(|p| p.exists())
        .or_else(|| {
            let d = default_exclusions_path();
            d.exists().then_some(d)
        });
    let excluded = excl_path
        .as_ref()
        .map(|p| {
            let s = load_exclusion_zobrist(p);
            println!(
                "exclusions loaded from {}: {} zobrist keys",
                p.display(),
                s.len()
            );
            s
        })
        .unwrap_or_default();

    let file = File::open(candidates_path).expect("open candidates");
    let reader = BufReader::new(file);
    let raw_lines: Vec<String> = reader
        .lines()
        .map_while(Result::ok)
        .filter(|l| !l.trim().is_empty())
        .collect();
    println!("candidates loaded: {}", raw_lines.len());

    let n_chunks = raw_lines.len().div_ceil(crate::loss::CHUNK);
    let mut chunk_outs: Vec<Vec<Cand>> = (0..n_chunks).map(|_| Vec::new()).collect();
    chunk_outs
        .par_iter_mut()
        .enumerate()
        .for_each(|(ci, slot)| {
            let start = ci * crate::loss::CHUNK;
            let end = (start + crate::loss::CHUNK).min(raw_lines.len());
            for line in &raw_lines[start..end] {
                let parts: Vec<&str> = line.split(';').collect();
                if parts.len() < 3 {
                    continue;
                }
                let fen = parts[0].trim();
                let Some(result) = parse_result(parts[1]) else {
                    continue;
                };
                let game_id = parts[2].trim().to_string();
                let Ok(fen_parsed) = Fen::from_ascii(fen.as_bytes()) else {
                    continue;
                };
                let Ok(pos) = fen_parsed.into_position::<Chess>(CastlingMode::Standard) else {
                    continue;
                };
                let zobrist = hash(&pos);
                if excluded.contains(&zobrist) {
                    continue;
                }
                if !is_truly_quiet(&pos, &params) {
                    continue;
                }
                let phi = board::phase(pos.board());
                slot.push(Cand {
                    fen: fen.to_string(),
                    result,
                    game_id,
                    zobrist,
                    phi,
                });
            }
        });

    let mut quiet: Vec<Cand> = Vec::new();
    for mut c in chunk_outs {
        quiet.append(&mut c);
    }
    println!("quiet after is_truly_quiet (+ exclusions): {}", quiet.len());
    let quiet_before_dedupe = quiet.len();

    let mut deduped = dedupe_mean(quiet);
    println!(
        "after global zobrist dedupe (mean label, first game_id): {}",
        deduped.len()
    );
    let quiet_before_cap = deduped.len();
    if deduped.len() > target_quiet {
        deduped.truncate(target_quiet);
    }
    let stopping = format!(
        "kept min(deduped, target_quiet={target_quiet}); quiet_before_dedupe={quiet_before_dedupe}; deduped_before_cap={quiet_before_cap}"
    );

    let game_ids: Vec<String> = deduped.iter().map(|c| c.game_id.clone()).collect();
    let (train_g, val_g, test_g) = split_games(&game_ids, seed);

    let mut train = Vec::new();
    let mut val = Vec::new();
    let mut test = Vec::new();
    let mut train_z = HashSet::new();
    let mut val_z = HashSet::new();
    let mut train_phi = Vec::new();
    let mut val_phi = Vec::new();
    let mut test_phi = Vec::new();

    for c in &deduped {
        if train_g.contains(&c.game_id) {
            train.push((c.fen.clone(), c.result, c.game_id.clone()));
            train_z.insert(c.zobrist);
            train_phi.push(c.phi);
        }
    }
    for c in &deduped {
        if val_g.contains(&c.game_id) {
            if train_z.contains(&c.zobrist) {
                continue;
            }
            val.push((c.fen.clone(), c.result, c.game_id.clone()));
            val_z.insert(c.zobrist);
            val_phi.push(c.phi);
        }
    }
    for c in &deduped {
        if test_g.contains(&c.game_id) {
            if train_z.contains(&c.zobrist) || val_z.contains(&c.zobrist) {
                continue;
            }
            test.push((c.fen.clone(), c.result, c.game_id.clone()));
            test_phi.push(c.phi);
        }
    }

    fs::create_dir_all(out_dir).expect("out dir");
    write_epd(&out_dir.join("train.epd"), &train);
    write_epd(&out_dir.join("val.epd"), &val);
    write_epd(&out_dir.join("test.epd"), &test);

    let suite_meta = build_suite_1k(out_dir, &val, &val_g, suite_pool, suite_size);

    let all_phi: Vec<f32> = train_phi
        .iter()
        .chain(val_phi.iter())
        .chain(test_phi.iter())
        .cloned()
        .collect();

    let manifest = json!({
        "counts": {
            "candidates": raw_lines.len(),
            "quiet_raw": quiet_before_dedupe,
            "all_quiet_deduped": quiet_before_cap,
            "train": train.len(),
            "val": val.len(),
            "test": test.len(),
            "games_train": train_g.len(),
            "games_val": val_g.len(),
            "games_test": test_g.len(),
            "exclusions": excluded.len(),
        },
        "exclusions_path": excl_path.as_ref().map(|p| p.display().to_string()),
        "wdl": {
            "train": wdl_balance(&train),
            "val": wdl_balance(&val),
            "test": wdl_balance(&test),
        },
        "phi_buckets": {
            "all": phi_buckets(&all_phi),
            "train": phi_buckets(&train_phi),
            "val": phi_buckets(&val_phi),
            "test": phi_buckets(&test_phi),
        },
        "suite_1k": suite_meta,
        "stopping_rule_quiet": stopping,
        "seed": seed,
        "target_quiet": target_quiet,
        "dedupe": "zobrist global; mean label; first game_id in file order",
    });

    let man_path = out_dir.join("manifest_partial.json");
    fs::write(
        &man_path,
        serde_json::to_string_pretty(&manifest).unwrap() + "\n",
    )
    .expect("write manifest_partial");
    manifest
}
