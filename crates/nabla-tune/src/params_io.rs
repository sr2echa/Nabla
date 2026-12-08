//! Load / dump `Params` and freezes JSON for fan-out jobs.

use nabla_core::Params;
use serde_json::{Map, Value, json};
use std::fs;
use std::path::Path;

use crate::table;

/// Serialise every coefficient to a flat name→f32 map.
pub fn params_to_map(p: &Params) -> Map<String, Value> {
    let mut m = Map::new();
    for name in Params::NAMES {
        m.insert(
            (*name).to_string(),
            json!(p.get(name).unwrap_or(0.0) as f64),
        );
    }
    m
}

/// Write `{ "param_hash", "k"?, "values": {...} }`.
pub fn write_params_file(path: &Path, p: &Params, k: Option<f64>) -> std::io::Result<()> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)?;
    }
    let mut obj = json!({
        "param_hash": p.hash_hex(),
        "values": params_to_map(p),
    });
    if let Some(k) = k {
        obj.as_object_mut().unwrap().insert("k".into(), json!(k));
    }
    fs::write(path, serde_json::to_string_pretty(&obj).unwrap() + "\n")
}

fn as_f32(v: &Value) -> Option<f32> {
    v.as_f64().map(|x| x as f32).or_else(|| {
        v.as_i64()
            .map(|x| x as f32)
            .or_else(|| v.as_u64().map(|x| x as f32))
    })
}

fn apply_map(p: &mut Params, map: &Map<String, Value>) {
    for (k, v) in map {
        if let Some(x) = as_f32(v) {
            let _ = p.set(k, x);
        } else if let Some(obj) = v.as_object() {
            // Nested { "new": … } / { "old": …, "new": … } from report files.
            if let Some(n) = obj.get("new").and_then(as_f32) {
                let _ = p.set(k, n);
            } else if let Some(n) = obj.get("value").and_then(as_f32) {
                let _ = p.set(k, n);
            }
        }
    }
}

/// Load params from a JSON file. Accepts:
/// - `{ "values": { name: number, … } }`
/// - `{ "params": { name: number|{new:number}, … } }` (report style)
/// - flat `{ name: number, … }`
/// - `{ "rounded": { "values": {…} } }`
pub fn load_params(path: &Path) -> Params {
    let text =
        fs::read_to_string(path).unwrap_or_else(|e| panic!("read params {}: {e}", path.display()));
    let v: Value = serde_json::from_str(&text)
        .unwrap_or_else(|e| panic!("parse params {}: {e}", path.display()));
    let mut p = Params::default();
    if let Some(obj) = v.as_object() {
        if let Some(values) = obj.get("values").and_then(|x| x.as_object()) {
            apply_map(&mut p, values);
        } else if let Some(rounded) = obj
            .get("rounded")
            .and_then(|x| x.get("values"))
            .and_then(|x| x.as_object())
        {
            apply_map(&mut p, rounded);
        } else if let Some(params) = obj.get("params").and_then(|x| x.as_object()) {
            apply_map(&mut p, params);
        } else {
            // Flat map — ignore known non-param keys.
            let skip = [
                "k",
                "rho",
                "param_hash",
                "param_hash_old",
                "param_hash_new",
                "timing",
                "frozen",
                "active",
                "eigenvalues",
                "mse",
                "collapse_guard",
                "trace",
                "at",
                "job",
            ];
            let mut flat = Map::new();
            for (k, val) in obj {
                if skip.contains(&k.as_str()) {
                    continue;
                }
                flat.insert(k.clone(), val.clone());
            }
            apply_map(&mut p, &flat);
        }
        if let Some(k) = obj.get("k").and_then(as_f32) {
            // k is not a Params field; callers read it separately via load_k.
            let _ = k;
        }
    }
    p
}

pub fn load_k(path: &Path) -> Option<f64> {
    let text = fs::read_to_string(path).ok()?;
    let v: Value = serde_json::from_str(&text).ok()?;
    v.get("k").and_then(|x| x.as_f64())
}

/// Freezes + active list produced by `hessian`.
#[derive(Clone, Debug)]
pub struct Freezes {
    pub frozen: Vec<String>,
    pub active: Vec<&'static str>,
    pub k: Option<f64>,
    pub params: Option<Params>,
}

pub fn load_freezes(path: &Path) -> Freezes {
    let text =
        fs::read_to_string(path).unwrap_or_else(|e| panic!("read freezes {}: {e}", path.display()));
    let v: Value = serde_json::from_str(&text)
        .unwrap_or_else(|e| panic!("parse freezes {}: {e}", path.display()));
    let gauge = v.get("gauge_rule").and_then(|x| x.as_str());
    if gauge != Some("v2.2") {
        panic!(
            "freezes {}: missing gauge_rule == \"v2.2\" (got {:?}); refusing Stage A path that could use the old max(cut, noise_floor) rule",
            path.display(),
            gauge
        );
    }
    let frozen: Vec<String> = v
        .get("frozen")
        .and_then(|x| x.as_array())
        .map(|a| {
            a.iter()
                .filter_map(|x| x.as_str().map(str::to_string))
                .collect()
        })
        .unwrap_or_default();
    let active_names: Vec<String> = v
        .get("active")
        .and_then(|x| x.as_array())
        .map(|a| {
            a.iter()
                .filter_map(|x| x.as_str().map(str::to_string))
                .collect()
        })
        .unwrap_or_else(|| {
            table::tuned()
                .iter()
                .copied()
                .filter(|n| !frozen.iter().any(|f| f == n))
                .map(str::to_string)
                .collect()
        });
    let active: Vec<&'static str> = active_names
        .iter()
        .filter_map(|n| table::tuned().iter().copied().find(|&t| t == n))
        .collect();
    let k = v.get("k").and_then(|x| x.as_f64());
    let params = if v.get("values").is_some() || v.get("params").is_some() {
        Some(load_params(path))
    } else {
        None
    };
    Freezes {
        frozen,
        active,
        k,
        params,
    }
}

pub fn write_json(path: &Path, value: &Value) {
    if let Some(parent) = path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    fs::write(path, serde_json::to_string_pretty(value).unwrap() + "\n")
        .unwrap_or_else(|e| panic!("write {}: {e}", path.display()));
    println!("wrote {}", path.display());
}
