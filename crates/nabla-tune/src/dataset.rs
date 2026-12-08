//! Dataset materialisation: quiet filter, Zobrist dedupe, game split.

use std::collections::HashSet;
use std::fs::{self, File};
use std::io::{BufRead, BufReader, Write};
use std::path::Path;

use nabla_core::board::{self, hash};
use nabla_core::select::qsearch_eval;
use nabla_core::{Params, evaluate};
use rayon::prelude::*;
use serde_json::{Value, json};
use shakmaty::fen::Fen;
use shakmaty::{CastlingMode, Chess, Position};

use crate::loss::{EVAL_L1, Sample};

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

pub fn materialize_dataset(
    candidates_path: &Path,
    out_dir: &Path,
    seed: u64,
    target_quiet: usize,
) -> Value {
    let params = Params::default();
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
                if !is_truly_quiet(&pos, &params) {
                    continue;
                }
                let zobrist = hash(&pos);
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
    println!("quiet after is_truly_quiet: {}", quiet.len());
    let quiet_before_cap = quiet.len();
    if quiet.len() > target_quiet {
        quiet.truncate(target_quiet);
    }
    let stopping = format!(
        "kept min(quiet, target_quiet={target_quiet}); quiet_before_cap={quiet_before_cap}"
    );

    let mut seen = HashSet::new();
    let mut deduped = Vec::new();
    for c in quiet {
        if seen.insert(c.zobrist) {
            deduped.push(c);
        }
    }
    println!("after global zobrist dedupe: {}", deduped.len());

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

    let all_phi: Vec<f32> = train_phi
        .iter()
        .chain(val_phi.iter())
        .chain(test_phi.iter())
        .cloned()
        .collect();

    let manifest = json!({
        "counts": {
            "candidates": raw_lines.len(),
            "quiet_raw": quiet_before_cap,
            "all_quiet_deduped": deduped.len(),
            "train": train.len(),
            "val": val.len(),
            "test": test.len(),
            "games_train": train_g.len(),
            "games_val": val_g.len(),
            "games_test": test_g.len(),
        },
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
        "stopping_rule_quiet": stopping,
        "seed": seed,
        "target_quiet": target_quiet,
    });

    let man_path = out_dir.join("manifest_partial.json");
    fs::write(
        &man_path,
        serde_json::to_string_pretty(&manifest).unwrap() + "\n",
    )
    .expect("write manifest_partial");
    manifest
}
