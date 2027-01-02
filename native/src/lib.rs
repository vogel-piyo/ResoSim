//! ResoSim の戦闘を Rust で回す（Python の `engine/` と、炎舞のコンテンツを写したもの）。
//! Python からは `native_sim/runner.py` が ctypes で `resosim_run` を呼ぶ。

pub mod content;
pub mod data;
pub mod fields;
pub mod rng;
pub mod sim;

use std::panic::{catch_unwind, AssertUnwindSafe};

/// 1つのビルドを seed ごとに回して合計ダメージを返す
pub fn run_seeds(ch: &sim::Character, seeds: &[u64]) -> Vec<f64> {
    seeds.iter().map(|&seed| run_one(ch, seed, false).0).collect()
}

pub fn run_one(ch: &sim::Character, seed: u64, trace: bool) -> (f64, Option<Vec<String>>) {
    let mut sim = sim::Sim::new(ch, seed);
    if trace { sim.trace = Some(Vec::new()); }
    sim.start();
    sim.run();
    (sim.total_damage, sim.trace)
}

/// `resosim_run_ex` の指定
pub struct Options { pub detail: bool, pub probe: bool, pub shadow: bool, pub expected: bool }

/// 1つのビルドを seed ごとに回し、合計と（指定があれば）スキル別の内訳・出た手・影の評価を JSON で返す
pub fn run_detail(ch: &sim::Character, seeds: &[u64], opts: &Options) -> String {
    use serde_json::{json, Value};
    let mut runs = Vec::with_capacity(seeds.len());
    for &seed in seeds {
        let mut s = sim::Sim::new(ch, seed);
        s.accumulate = opts.expected;
        if opts.detail { s.skill_stats = Some((Vec::new(), Default::default())); }
        if opts.probe { s.probed = Some(vec![false; ch.rotation_steps]); }
        if opts.shadow {
            let n = ch.shadows.len();
            s.shadow_acc = Some(sim::ShadowAcc { base_total: 0.0, totals: vec![0.0; n], ratios: vec![1.0; n] });
        }
        s.start();
        s.run();
        let mut run = serde_json::Map::new();
        run.insert("total".into(), json!(s.total_damage));
        run.insert("attacks".into(), json!(s.attack_count));
        if let Some((order, stats)) = &s.skill_stats {
            let rows: Vec<Value> = order.iter().map(|name| {
                let (damage, count, lucky, luck) = stats[name];
                let label = if *name == sim::NO_NAME { Value::Null } else { json!(ch.names.names[*name as usize]) };
                json!([label, damage, count, lucky, luck])
            }).collect();
            run.insert("skills".into(), Value::Array(rows));
        }
        if let Some(probed) = &s.probed {
            let fired: Vec<usize> = probed.iter().enumerate().filter(|(_, f)| **f).map(|(i, _)| i).collect();
            run.insert("probed".into(), json!(fired));
        }
        if let Some(acc) = &s.shadow_acc {
            run.insert("shadow_base".into(), json!(acc.base_total));
            run.insert("shadow".into(), json!(acc.totals));
        }
        runs.push(Value::Object(run));
    }
    json!({ "runs": runs }).to_string()
}

fn write_message(buf: *mut u8, cap: usize, msg: &str) {
    if buf.is_null() || cap == 0 { return; }
    let bytes = msg.as_bytes();
    let n = bytes.len().min(cap - 1);
    unsafe {
        std::ptr::copy_nonoverlapping(bytes.as_ptr(), buf, n);
        *buf.add(n) = 0;
    }
}

/// 戻り値: 0 成功、1 未対応（Python で回すこと）、2 内部エラー（メッセージを `err` に書く）
#[no_mangle]
pub extern "C" fn resosim_run(json: *const u8, len: usize, seeds: *const u64, n: usize, out: *mut f64,
                              err: *mut u8, err_cap: usize) -> i32 {
    let result = catch_unwind(AssertUnwindSafe(|| {
        let text = unsafe { std::str::from_utf8_unchecked(std::slice::from_raw_parts(json, len)) };
        let seeds = unsafe { std::slice::from_raw_parts(seeds, n) };
        match content::load::load(text) {
            Ok(ch) => Ok(run_seeds(&ch, seeds)),
            Err(e) => Err(e.0),
        }
    }));
    match result {
        Ok(Ok(totals)) => {
            unsafe { std::ptr::copy_nonoverlapping(totals.as_ptr(), out, totals.len()); }
            0
        }
        Ok(Err(msg)) => { write_message(err, err_cap, &msg); 1 }
        Err(panic) => {
            let msg = panic.downcast_ref::<String>().cloned()
                .or_else(|| panic.downcast_ref::<&str>().map(|s| s.to_string()))
                .unwrap_or_else(|| "panic".into());
            write_message(err, err_cap, &msg);
            2
        }
    }
}

/// `resosim_run` に、スキル別の内訳・出た手・影の評価を足したもの。結果は JSON（UTF-8）で、`*out`/`*out_len` に
/// Rust が確保した領域を返す（読んだら `resosim_free` で返すこと）。`options` は {"detail", "probe", "shadow", "expected"}
/// （真偽。"expected" は期待値の1本道＝出来事も確率を積む）。
/// 戻り値は `resosim_run` と同じ。
#[no_mangle]
pub extern "C" fn resosim_run_ex(json: *const u8, len: usize, seeds: *const u64, n: usize,
                                 options: *const u8, options_len: usize, out: *mut *mut u8, out_len: *mut usize,
                                 err: *mut u8, err_cap: usize) -> i32 {
    let result = catch_unwind(AssertUnwindSafe(|| {
        let text = unsafe { std::str::from_utf8_unchecked(std::slice::from_raw_parts(json, len)) };
        let seeds = unsafe { std::slice::from_raw_parts(seeds, n) };
        let opts_text = unsafe { std::str::from_utf8_unchecked(std::slice::from_raw_parts(options, options_len)) };
        let o: serde_json::Value = serde_json::from_str(opts_text).unwrap_or(serde_json::Value::Null);
        let flag = |k: &str| o.get(k).and_then(|x| x.as_bool()).unwrap_or(false);
        let opts = Options { detail: flag("detail"), probe: flag("probe"), shadow: flag("shadow"), expected: flag("expected") };
        match content::load::load(text) {
            Ok(ch) => Ok(run_detail(&ch, seeds, &opts)),
            Err(e) => Err(e.0),
        }
    }));
    match result {
        Ok(Ok(text)) => {
            let boxed = text.into_bytes().into_boxed_slice();
            unsafe {
                *out_len = boxed.len();
                *out = Box::into_raw(boxed) as *mut u8;
            }
            0
        }
        Ok(Err(msg)) => { write_message(err, err_cap, &msg); 1 }
        Err(panic) => {
            let msg = panic.downcast_ref::<String>().cloned()
                .or_else(|| panic.downcast_ref::<&str>().map(|s| s.to_string()))
                .unwrap_or_else(|| "panic".into());
            write_message(err, err_cap, &msg);
            2
        }
    }
}

/// `resosim_run_ex` が返した領域を返す
#[no_mangle]
pub extern "C" fn resosim_free(ptr: *mut u8, len: usize) {
    if ptr.is_null() { return; }
    unsafe { drop(Box::from_raw(std::ptr::slice_from_raw_parts_mut(ptr, len))); }
}

/// WASM 版（`web/runtime.mjs`）が入力を書く領域を確保する。8バイト境界（seed の u64 も置ける）。
/// `resosim_dealloc` に同じ長さで返すこと。確保できなければ null
#[no_mangle]
pub extern "C" fn resosim_alloc(len: usize) -> *mut u8 {
    match std::alloc::Layout::from_size_align(len.max(1), 8) {
        Ok(layout) => unsafe { std::alloc::alloc(layout) },
        Err(_) => std::ptr::null_mut(),
    }
}

/// `resosim_alloc` で確保した領域を返す
#[no_mangle]
pub extern "C" fn resosim_dealloc(ptr: *mut u8, len: usize) {
    if ptr.is_null() { return; }
    unsafe { std::alloc::dealloc(ptr, std::alloc::Layout::from_size_align_unchecked(len.max(1), 8)); }
}

/// ビルドしたときの `src/` の中身のハッシュ（`build.rs`。NUL 終端の16桁の16進）。
/// Python が手元のソースと比べ、違えば古い DLL として使わない
#[no_mangle]
pub extern "C" fn resosim_source_hash() -> *const u8 {
    concat!(env!("RESOSIM_SOURCE_HASH"), "\0").as_ptr()
}
