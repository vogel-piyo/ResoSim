//! 書き出した JSON（`src/ResoSim/native_sim/export.py`）の読み込みと、属性（props）の読み出し。

use serde_json::{Map, Value};
use std::collections::HashMap;
use std::hash::{BuildHasherDefault, Hasher};
use std::rc::Rc;

/// 小さな整数・短い文字列用の速いハッシュ（rustc の FxHasher と同じ形）
#[derive(Default, Clone, Copy)]
pub struct FxHasher { hash: u64 }

impl Hasher for FxHasher {
    #[inline]
    fn write(&mut self, bytes: &[u8]) {
        for chunk in bytes.chunks(8) {
            let mut v = 0u64;
            for (i, b) in chunk.iter().enumerate() { v |= (*b as u64) << (8 * i); }
            self.add(v);
        }
    }
    #[inline] fn write_u8(&mut self, i: u8) { self.add(i as u64); }
    #[inline] fn write_u32(&mut self, i: u32) { self.add(i as u64); }
    #[inline] fn write_u64(&mut self, i: u64) { self.add(i); }
    #[inline] fn write_usize(&mut self, i: usize) { self.add(i as u64); }
    #[inline] fn finish(&self) -> u64 { self.hash }
}

impl FxHasher {
    #[inline]
    fn add(&mut self, v: u64) { self.hash = (self.hash.rotate_left(5) ^ v).wrapping_mul(0x51_7c_c1_b7_27_22_0a_95); }
}

pub type FxMap<K, V> = HashMap<K, V, BuildHasherDefault<FxHasher>>;

pub type Props = Map<String, Value>;

#[derive(Debug)]
pub struct Unsupported(pub String);

pub type Res<T> = Result<T, Unsupported>;

pub fn unsupported<T>(msg: impl Into<String>) -> Res<T> {
    Err(Unsupported(msg.into()))
}

/// JSON の数（"inf"/"-inf" の文字列も）を f64 にする。真偽値は 0/1。
pub fn num(v: &Value) -> Option<f64> {
    match v {
        Value::Number(n) => n.as_f64(),
        Value::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
        Value::String(s) if s == "inf" => Some(f64::INFINITY),
        Value::String(s) if s == "-inf" => Some(f64::NEG_INFINITY),
        _ => None,
    }
}

pub trait PropsExt {
    fn f(&self, key: &str) -> f64;
    fn fo(&self, key: &str) -> Option<f64>;
    fn fd(&self, key: &str, default: f64) -> f64;
    fn b(&self, key: &str) -> bool;
    fn s(&self, key: &str) -> Option<&str>;
    fn list(&self, key: &str) -> &[Value];
    fn class(&self, key: &str) -> Option<&str>;
    fn has(&self, key: &str) -> bool;
}

static EMPTY: Vec<Value> = Vec::new();

impl PropsExt for Props {
    fn f(&self, key: &str) -> f64 {
        match self.get(key).and_then(num) {
            Some(x) => x,
            None => panic!("数の属性が無い: {key}"),
        }
    }
    fn fo(&self, key: &str) -> Option<f64> { self.get(key).and_then(num) }
    fn fd(&self, key: &str, default: f64) -> f64 { self.fo(key).unwrap_or(default) }
    fn b(&self, key: &str) -> bool {
        match self.get(key) {
            Some(Value::Bool(b)) => *b,
            Some(v) => num(v).map(|x| x != 0.0).unwrap_or(false),
            None => false,
        }
    }
    fn s(&self, key: &str) -> Option<&str> { self.get(key).and_then(|v| v.as_str()) }
    fn list(&self, key: &str) -> &[Value] {
        match self.get(key) {
            Some(Value::Array(a)) => a,
            _ => &EMPTY,
        }
    }
    fn class(&self, key: &str) -> Option<&str> {
        self.get(key).and_then(|v| v.get("$class")).and_then(|v| v.as_str())
    }
    fn has(&self, key: &str) -> bool { matches!(self.get(key), Some(v) if !v.is_null()) }
}

pub fn vnum(v: &Value) -> f64 { num(v).unwrap_or_else(|| panic!("数ではない: {v}")) }

/// 書き出したクラス（属性に出てきたものと、コードの中で作るもの）。
pub struct ClassInfo {
    pub name: String,
    pub behaviour: String,
    pub mro: Vec<u32>,
    pub hooks: Vec<String>,
    pub constant_raw: bool,
    pub affects_recast_speed: bool,
    pub props: Rc<Props>,
}

#[derive(Default)]
pub struct Classes {
    pub ids: HashMap<String, u32>,
    pub names: Vec<String>,
    pub info: FxMap<u32, Rc<ClassInfo>>,
}

impl Classes {
    pub fn intern(&mut self, name: &str) -> u32 {
        if let Some(&id) = self.ids.get(name) { return id; }
        let id = self.names.len() as u32;
        self.names.push(name.to_string());
        self.ids.insert(name.to_string(), id);
        id
    }
    pub fn id(&self, name: &str) -> Option<u32> { self.ids.get(name).copied() }
    /// 短い名前（`Ignition.Buff` のように末尾が一致するもの）でクラスを探す。
    pub fn find(&self, suffix: &str) -> Option<u32> {
        let dotted = format!(".{suffix}");
        for (name, &id) in &self.ids {
            if name.ends_with(&dotted) && self.info.contains_key(&id) { return Some(id); }
        }
        None
    }
    pub fn read_class(&mut self, v: &Value) -> Rc<ClassInfo> {
        let name = v["cls"].as_str().unwrap().to_string();
        let id = self.intern(&name);
        let mro = v["mro"].as_array().unwrap().iter().map(|m| self.intern(m.as_str().unwrap())).collect();
        let hooks = v["hooks"].as_array().unwrap().iter().map(|h| h.as_str().unwrap().to_string()).collect();
        let props = match v.get("props") { Some(Value::Object(m)) => m.clone(), _ => Map::new() };
        let info = Rc::new(ClassInfo {
            name,
            behaviour: v["behaviour"].as_str().unwrap().to_string(),
            mro,
            hooks,
            constant_raw: v["constant_raw"].as_bool().unwrap_or(false),
            affects_recast_speed: v["affects_recast_speed"].as_bool().unwrap_or(true),
            props: Rc::new(props),
        });
        self.info.entry(id).or_insert_with(|| info.clone());
        info
    }
    pub fn is_a(&self, cls: u32, base: u32) -> bool {
        match self.info.get(&cls) {
            Some(info) => info.mro.contains(&base),
            None => cls == base,
        }
    }
}

/// 振る舞いのクラスの短い名前（`game_data.skills.twin_striker_crimson.BurningRush` → `BurningRush`）。
pub fn short(name: &str) -> &str {
    let parts: Vec<&str> = name.split('.').collect();
    // 入れ子のクラス（`Ignition.Buff`）は2つ。モジュールは小文字で始まる
    let mut start = parts.len() - 1;
    while start > 0 && parts[start - 1].chars().next().map_or(false, |c| c.is_uppercase()) {
        start -= 1;
    }
    let begin = parts[..start].iter().map(|p| p.len() + 1).sum::<usize>();
    &name[begin..]
}
