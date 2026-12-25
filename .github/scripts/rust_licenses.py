"""Rust の DLL（`native/`）に入るクレートのライセンス文を、ライセンス文のファイルの末尾に足す（release.yml から呼ぶ。
Web 版の `build_web.py` は `license_text` を使う）。

    python .github/scripts/rust_licenses.py <出力ファイル> [native/Cargo.toml]

`cargo metadata` で依存のクレートを辿り、各クレートのフォルダにある LICENSE・COPYING などのファイルを並べる。
Rust の標準ライブラリ（DLL に静的に入る。MIT OR Apache-2.0）は、ツールチェーンに入っている MIT の文と、標準ライブラリが使う
クレートの文（`COPYRIGHT-library.html`。MIT の文があるものは、選べるもう一方の Apache-2.0 の文を省く）を足す。
ライセンス文のファイルが見つからないクレートは、ライセンス名だけを書いて警告を出す。
"""

import html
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


def std_docs():
    sysroot = subprocess.run(["rustc", "--print", "sysroot"], check=True, capture_output=True, text=True).stdout.strip()
    return Path(sysroot) / "share" / "doc" / "rust"


def std_crates(page):
    """`COPYRIGHT-library.html` の「Out-of-tree dependencies」を `(見出し, [(ファイル名, 文), ...])` の並びにする。"""
    out = []
    for block in re.split(r"<h3>", page)[1:]:
        title, _, body = block.partition("</h3>")
        license_name = re.search(r"<b>License:</b>\s*(.*?)</p>", body)
        files = re.findall(r"<summary><code>(.*?)</code></summary>\s*<pre>(.*?)</pre>", body, re.DOTALL)
        if any("MIT" in name for name, _ in files):
            files = [(name, text) for name, text in files if "APACHE" not in name.upper()]
        name = html.unescape(re.sub(r"[^\x20-\x7e]", "", title)).strip()
        out.append((f"{name} ({html.unescape(license_name.group(1)) if license_name else 'license unknown'})",
                    [(html.unescape(name), html.unescape(text).strip("\n")) for name, text in files]))
    return out


def license_text(manifest):
    """標準ライブラリと、`manifest` の依存のクレートのライセンス文。"""
    parts = [f"{RULE}\nRust standard library (MIT OR Apache-2.0)\nhttps://github.com/rust-lang/rust/blob/master/COPYRIGHT\n{RULE}\n"]
    docs = std_docs()
    if (docs / "licenses" / "MIT.txt").is_file():
        parts.append((docs / "licenses" / "MIT.txt").read_text(encoding="utf-8"))
    else:
        print("警告: Rust の標準ライブラリのライセンス文が見つからない", file=sys.stderr)
    library = docs / "COPYRIGHT-library.html"
    used = std_crates(library.read_text(encoding="utf-8")) if library.is_file() else []
    if not used:
        print("警告: Rust の標準ライブラリが使うクレートのライセンス文が見つからない", file=sys.stderr)
    for title, files in used:
        parts.append(f"{RULE}\nRust standard library: {title}\n{RULE}\n")
        parts += [f"--- {name} ---\n{text}\n" for name, text in files]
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
    return "\n".join(parts)


def main(argv):
    output = Path(argv[0])
    manifest = Path(argv[1]) if len(argv) > 1 else Path("native") / "Cargo.toml"
    with output.open("a", encoding="utf-8") as f:
        f.write("\n\n" + license_text(manifest))
    print(f"{output} に Rust のクレート {len(crates(manifest))} 個のライセンス文を足した")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
