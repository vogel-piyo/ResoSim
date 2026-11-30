//! `src/` の中身のハッシュを DLL に埋め込む（`resosim_source_hash`）。Python（`native_sim/runner.py` の
//! `source_hash`）が同じ計算で手元のソースと比べ、違えば古い DLL として使わない。
//! 計算: パス（`src/` からの相対・`/` 区切り）の順に、パス・0・中身（CRLF を LF に）・0 を FNV-1a 64 で。
use std::fs;
use std::path::{Path, PathBuf};

fn walk(dir: &Path, out: &mut Vec<PathBuf>) {
    for entry in fs::read_dir(dir).unwrap() {
        let path = entry.unwrap().path();
        if path.is_dir() {
            walk(&path, out);
        } else {
            out.push(path);
        }
    }
}

fn main() {
    let root = Path::new("src");
    let mut files = Vec::new();
    walk(root, &mut files);
    let mut named: Vec<(String, PathBuf)> = files
        .into_iter()
        .map(|p| {
            let rel = p.strip_prefix(root).unwrap();
            let name = rel.components().map(|c| c.as_os_str().to_string_lossy().into_owned()).collect::<Vec<_>>().join("/");
            (name, p)
        })
        .collect();
    named.sort();
    let mut hash: u64 = 0xcbf29ce484222325;
    let mut feed = |bytes: &[u8]| {
        for &b in bytes {
            hash ^= b as u64;
            hash = hash.wrapping_mul(0x100000001b3);
        }
    };
    for (name, path) in &named {
        let data = fs::read(path).unwrap();
        let mut text = Vec::with_capacity(data.len());
        let mut i = 0;
        while i < data.len() {
            if data[i] == b'\r' && i + 1 < data.len() && data[i + 1] == b'\n' {
                i += 1;
                continue;
            }
            text.push(data[i]);
            i += 1;
        }
        feed(name.as_bytes());
        feed(&[0]);
        feed(&text);
        feed(&[0]);
    }
    println!("cargo:rustc-env=RESOSIM_SOURCE_HASH={:016x}", hash);
    println!("cargo:rerun-if-changed=src");
}
