"""Rust の DLL（`native/`）に入るクレートのライセンス文を、ライセンス文のファイルの末尾に足す（release.yml から呼ぶ）。

    python .github/scripts/rust_licenses.py <出力ファイル> [native/Cargo.toml]

`cargo metadata` で依存のクレートを辿り、各クレートのフォルダにある LICENSE・COPYING などのファイルを並べる。
Rust の標準ライブラリ（DLL に静的に入る。MIT OR Apache-2.0）は、ツールチェーンに入っている MIT の文を足す。
ライセンス文のファイルが見つからないクレートは、ライセンス名だけを書いて警告を出す。
"""

import json
import re
import subprocess
import sys
from pathlib import Path

LICENSE_FILE = re.compile(r"(LICEN[CS]E|COPYING|NOTICE|AUTHORS)", re.IGNORECASE)
RULE = "=" * 78


def crates(manifest):
    out = subprocess.run(
        ["cargo", "metadata", "--format-version", "1", "--locked", "--manifest-path", str(manifest)],
        check=True, capture_output=True, text=True, encoding="utf-8",
    ).stdout
    data = json.loads(out)
    root = data["resolve"]["root"]
    return sorted((p for p in data["packages"] if p["id"] != root), key=lambda p: p["name"])


def std_license():
    sysroot = subprocess.run(["rustc", "--print", "sysroot"], check=True, capture_output=True, text=True).stdout.strip()
    path = Path(sysroot) / "share" / "doc" / "rust" / "licenses" / "MIT.txt"
    return path.read_text(encoding="utf-8") if path.exists() else None


def main(argv):
    output = Path(argv[0])
    manifest = Path(argv[1]) if len(argv) > 1 else Path("native") / "Cargo.toml"
    parts = []
    text = std_license()
    parts.append(f"{RULE}\nRust standard library (MIT OR Apache-2.0)\nhttps://github.com/rust-lang/rust/blob/master/COPYRIGHT\n{RULE}\n")
    if text:
        parts.append(text)
    else:
        print("警告: Rust の標準ライブラリのライセンス文が見つからない", file=sys.stderr)
    for crate in crates(manifest):
        folder = Path(crate["manifest_path"]).parent
        files = sorted(p for p in folder.iterdir() if p.is_file() and LICENSE_FILE.search(p.name))
        header = f"{RULE}\n{crate['name']} {crate['version']} ({crate.get('license') or 'license unknown'})\n{RULE}\n"
        parts.append(header)
        if not files:
            print(f"警告: {crate['name']} のライセンス文が見つからない", file=sys.stderr)
            continue
        for path in files:
            parts.append(f"--- {path.name} ---\n{path.read_text(encoding='utf-8', errors='replace')}\n")
    with output.open("a", encoding="utf-8") as f:
        f.write("\n\n" + "\n".join(parts))
    print(f"{output} に Rust のクレート {len(crates(manifest))} 個のライセンス文を足した")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
