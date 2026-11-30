"""exe に同梱されるサードパーティのライセンス文を1つのファイルにまとめる（release.yml から呼ぶ）。

    python .github/scripts/third_party_licenses.py <出力ファイル> [パッケージ ...]

まとめるもの:
- Python 本体の LICENSE.txt（PyInstaller が実行環境を同梱するため。OpenSSL・zlib・libffi など Python が
  内蔵する部品のライセンスもこの中に入っている）
- 渡したパッケージ（既定は pywebview）と、それが今の環境で実際に引き込む依存パッケージのすべて。
  環境マーカー（Windows だけの依存など）は今の環境で評価するので、exe を作る環境で動かすこと

PyInstaller 自身は入れない（起動部分は GPL の例外条項で、作った exe に表示の義務が無い）。
ライセンス文のファイルが見つからないパッケージは、MIT ならメタデータの作者名で MIT の標準の文を補い
（MIT は著作権表示と許諾文の同梱が条件のため）、それ以外はライセンス名だけを書いて警告を出す。
"""

import re
import sys
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement

LICENSE_FILE = re.compile(r"(LICEN[CS]E|COPYING|NOTICE|AUTHORS)", re.IGNORECASE)
RULE = "=" * 78

MIT_TEXT = """Copyright (c) {author}

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE."""


def canonical(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def dependency_tree(roots):
    """roots から辿れる、今の環境に入っているパッケージ（名前の順）。"""
    seen = {}
    stack = list(roots)
    while stack:
        name = stack.pop()
        key = canonical(name)
        if key in seen:
            continue
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            raise SystemExit(f"入っていないパッケージ: {name}")
        seen[key] = dist
        for spec in dist.requires or ():
            req = Requirement(spec)
            # extras の依存は入れない（extra を指定して入れていないので同梱されない）
            if req.marker is not None and not req.marker.evaluate({"extra": ""}):
                continue
            stack.append(req.name)
    return [seen[key] for key in sorted(seen)]


def license_texts(dist):
    texts = []
    for file in dist.files or ():
        if LICENSE_FILE.search(Path(str(file)).name):
            path = Path(dist.locate_file(file))
            if path.is_file():
                texts.append((str(file), path.read_text(encoding="utf-8", errors="replace").strip()))
    return texts


def license_name(dist):
    meta = dist.metadata
    name = (meta.get("License-Expression") or meta.get("License") or "").strip()
    if name and len(name) <= 100 and "\n" not in name:
        return name
    # License の欄にライセンス文が丸ごと入っているものは、分類子の名前を使う
    classifiers = [c.split("::")[-1].strip() for c in meta.get_all("Classifier") or () if c.startswith("License ::")]
    return ", ".join(classifiers) or "不明"


def python_license():
    for base in (Path(sys.base_prefix), Path(sys.base_prefix) / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}"):
        for name in ("LICENSE.txt", "LICENSE"):
            path = base / name
            if path.is_file():
                return path.read_text(encoding="utf-8", errors="replace").strip()
    raise SystemExit(f"Python の LICENSE が見つからない（{sys.base_prefix}）")


def main(argv):
    if not argv:
        raise SystemExit(__doc__)
    out, roots = Path(argv[0]), argv[1:] or ["pywebview"]
    parts = [
        "ResoSim の配布物に同梱されているサードパーティのソフトウェアと、そのライセンス文です。",
        "",
    ]
    version = sys.version.split()[0]
    parts += [RULE, f"Python {version}（Python Software Foundation License）", RULE, "", python_license(), ""]
    missing = []
    for dist in dependency_tree(roots):
        name, ver = dist.metadata["Name"], dist.version
        parts += [RULE, f"{name} {ver}（{license_name(dist)}）"]
        home = dist.metadata.get("Home-page") or next(
            (u.split(",", 1)[1].strip() for u in dist.metadata.get_all("Project-URL") or () if "," in u), "")
        if home:
            parts.append(home)
        parts += [RULE, ""]
        texts = license_texts(dist)
        if not texts and license_name(dist).upper() in ("MIT", "MIT LICENSE"):
            author = dist.metadata.get("Author") or dist.metadata.get("Author-email") or f"the {name} authors"
            parts += ["（パッケージにライセンス文のファイルが無いので、MIT の標準の文をメタデータの作者名で補った）",
                      MIT_TEXT.format(author=author), ""]
        elif not texts:
            missing.append(name)
            parts += [f"（パッケージにライセンス文のファイルが含まれていません。ライセンス: {license_name(dist)}）", ""]
        for file, text in texts:
            parts += [f"--- {file} ---", text, ""]
    out.write_text("\n".join(parts) + "\n", encoding="utf-8")
    names = ", ".join(canonical(d.metadata["Name"]) for d in dependency_tree(roots))
    print(f"{out}: Python {version}, {names}")
    for name in missing:
        # GitHub Actions のログに警告として出る
        print(f"::warning::{name} にライセンス文のファイルが無い（ライセンス名だけを書いた）")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
