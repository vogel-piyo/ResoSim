"""Web 版（GitHub Pages に置く静的なサイト）を作る。

    python build_web.py                     # → dist/web/
    python build_web.py --pyodide <フォルダ>  # 展開済みの Pyodide（npm の pyodide）を使う（ダウンロードしない）
    python build_web.py --serve             # 作ったものを手元で見る（http://127.0.0.1:8081。file:// では動かない）
    node web/verify.mjs dist/web            # Python の戦闘と同じ値になるかの確かめ

要るもの: Rust と、その WASM の対象（`rustup target add wasm32-unknown-unknown`）。

サーバーは無く、画面（`src/ResoSim/webapp/static`）が、ブラウザの Web Worker の中の Python（Pyodide）で `src/ResoSim` を
そのまま動かす。戦闘は Rust（`native/`）を WASM にしたもの。最適化と価値表は、計算を複数の Web Worker に分けて回す。
出力の中身:

- `index.html`・`app.js`・`build.js`・`style.css` … exe と同じ画面（`index.html` にだけ手を入れる）
- `card.png` … URL を X などに貼ったときに出る画像
- `backend.js`・`worker.mjs`・`runtime.mjs` … サーバーの代わり（`web/`）
- `app.zip` … Python のソース、`resosim.wasm` … Rust の戦闘、`pyodide-<版>/` … Python 本体
- `LICENSES.txt` … 同梱するもののライセンス。Pyodide に入っている部品の文は `web/licenses/`（`PYODIDE_LICENSES`）、
  Rust の標準ライブラリとクレートの文は `.github/scripts/rust_licenses.py` が集める

ファイルの参照には中身のハッシュを付ける（`?v=`。新しい版を置いたときに、ブラウザに残った古いファイルと混ざらないように）。
"""

import argparse
import base64
import functools
import hashlib
import http.server
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from html import escape as html_escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "src" / "ResoSim"
STATIC = SOURCE / "webapp" / "static"
WEB = ROOT / "web"
TARGET = "wasm32-unknown-unknown"

PYODIDE_VERSION = "314.0.8"
PYODIDE_URL = f"https://registry.npmjs.org/pyodide/-/pyodide-{PYODIDE_VERSION}.tgz"
PYODIDE_SHA512 = "74Wq1kXOC+CCEzAfxuRAO701nAcCMLjf8NrwvWpu8S41dVMXwXmLQ05dYB+F4e46AdnGo0oq7YHSVUpHsoarLQ=="
PYODIDE_FILES = ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json")

WEB_FILES = ("backend.js", "worker.mjs", "runtime.mjs", "card.png")
STATIC_FILES = ("app.js", "build.js", "style.css")

# URL を X・Discord などに貼ったときに出るカード（`card_tags`）。画像は `web/card.png`（元は `web/card.html`）。
# 画像と URL は、読みに来る側が相対の参照を解決しないので、公開する場所の URL で書く
SITE_URL = "https://vogel-piyo.github.io/ResoSim/"
CARD_TITLE = "ResoSim - スタレゾのビルドのダメージ計算と最適化"
CARD_DESCRIPTION = ("「ブループロトコル：スターレゾナンス」のビルドを組み、与ダメージの計算とビルド・ローテーションの最適化ができる"
                    "非公式ツールです。ツインストライカーの炎舞型・双炎型に対応しています。インストールは要りません。")

PYTHON_VERSION, EMSCRIPTEN_VERSION = "3.14.2", "5.0.3"

# Pyodide（pyodide.asm.wasm・pyodide.asm.mjs・pyodide.mjs・python_stdlib.zip）に入っているものと、そのライセンス文
# （`web/licenses/` のファイル。配布元の同じ版のもの）。入っているものと版は、その版の Pyodide のソースの
# Makefile.envs・cpython/Makefile・cpython/Setup.local と Emscripten の ports の定義で決まる。
# **Pyodide の版を上げたら見直し**、`PYODIDE_LICENSES_VERSION` を同じ版にする（違えば作らずに止まる）。
PYODIDE_LICENSES_VERSION = "314.0.8"
_CPYTHON = f"https://github.com/python/cpython/blob/v{PYTHON_VERSION}"
_EMSCRIPTEN = f"https://github.com/emscripten-core/emscripten/blob/{EMSCRIPTEN_VERSION}"
PYODIDE_LICENSES = (   # (名前・版, ライセンス, 配布元, ファイル)
    (f"Pyodide {PYODIDE_LICENSES_VERSION}・hiwire", "MPL-2.0",
     f"https://github.com/pyodide/pyodide/tree/{PYODIDE_LICENSES_VERSION}\n"
     "https://github.com/pyodide/hiwire/tree/6a1e67280a15d929ebeceee54a6358c9c8d5f697\n"
     "（どちらも変更せずに使っている。ソースは上の URL で手に入る）", "mpl-2.0.txt"),
    ("error-stack-parser・stackframe", "MIT", "https://github.com/stacktracejs/error-stack-parser", "stackframe.txt"),
    ("@arrowood.dev/socket", "MIT", "https://github.com/Ethan-Arrowood/socket", "socket.txt"),
    (f"Python {PYTHON_VERSION}", "PSF-2.0", f"{_CPYTHON}/LICENSE", "python.txt"),
    ("Python に組み込まれているもの（libmpdec・expat・mimalloc など）", "それぞれの文のとおり",
     f"{_CPYTHON}/Doc/license.rst", "python-incorporated.txt"),
    ("HACL*（Python のハッシュ関数）", "MIT", "https://github.com/hacl-star/hacl-star", "hacl.txt"),
    ("Expat 2.7.3", "MIT", "https://github.com/libexpat/libexpat", "expat.txt"),
    ("libffi", "MIT", "https://github.com/libffi/libffi/tree/f08493d249d2067c8b3207ba46693dd858f95db3", "libffi.txt"),
    ("zlib 1.3.1", "Zlib", "https://github.com/madler/zlib/tree/v1.3.1", "zlib.txt"),
    ("bzip2 1.0.6", "bzip2-1.0.6", "https://github.com/emscripten-ports/bzip2/tree/1.0.6", "bzip2.txt"),
    ("XZ Utils 5.2.2（入っているのは liblzma だけ）", "パブリックドメイン", "https://tukaani.org/xz/", "xz.txt"),
    ("Zstandard 1.5.7", "BSD-3-Clause", "https://github.com/facebook/zstd/tree/v1.5.7", "zstd.txt"),
    ("SQLite 3.39.0", "パブリックドメイン", "https://www.sqlite.org/copyright.html", "sqlite.txt"),
    (f"Emscripten {EMSCRIPTEN_VERSION}", "MIT OR NCSA", f"{_EMSCRIPTEN}/LICENSE", "emscripten.txt"),
    ("MiniLZ4（node-lz4 から）", "MIT", f"{_EMSCRIPTEN}/third_party/mini-lz4.js", "mini-lz4.txt"),
    ("musl", "MIT", f"{_EMSCRIPTEN}/system/lib/libc/musl/COPYRIGHT", "musl.txt"),
    ("musl のソースのファイルごとの表示", "それぞれの文のとおり", f"{_EMSCRIPTEN}/system/lib/libc/musl", "musl-sources.txt"),
    ("dlmalloc 2.8.6", "CC0-1.0（パブリックドメイン）", f"{_EMSCRIPTEN}/system/lib/dlmalloc.c", "dlmalloc.txt"),
    ("LLVM の compiler-rt・libc++・libc++abi・libunwind・LLVM libc", "Apache-2.0 WITH LLVM-exception（古い部分は MIT OR NCSA）",
     f"{_EMSCRIPTEN}/system/lib", "llvm.txt"),
)
RULE = "=" * 78


def licenses(rust):
    """`LICENSES.txt` の中身。`rust` は Rust の標準ライブラリとクレートのライセンス文（`rust_license_text`）。"""
    if PYODIDE_LICENSES_VERSION != PYODIDE_VERSION:
        raise SystemExit(f"Pyodide {PYODIDE_VERSION} に入っているもののライセンス文を見直してください（web/licenses/ は {PYODIDE_LICENSES_VERSION} のもの）")
    own = next(p for p in (ROOT / "LICENSE", ROOT / "public" / "LICENSE") if p.is_file())
    parts = ["ResoSim の Web 版に入っているもののライセンス\n\n"
             "ResoSim 本体、Pyodide（ブラウザで動く Python）とその中に入っているもの、戦闘の計算（Rust）に入っているものの順に並べています。\n",
             f"{RULE}\nResoSim（MIT）\n{RULE}\n\n{own.read_text(encoding='utf-8')}"]
    for name, license_name, url, file in PYODIDE_LICENSES:
        text = (WEB / "licenses" / file).read_text(encoding="utf-8")
        parts.append(f"{RULE}\n{name}（{license_name}）\n{url}\n{RULE}\n\n{text}")
    return "\n\n".join([*(part.strip("\n") for part in parts), rust.strip("\n")]) + "\n"


def rust_license_text():
    """戦闘の WASM に入る Rust の標準ライブラリとクレートのライセンス文。exe と同じスクリプトで集める。"""
    script = next(p for p in (ROOT / folder / ".github" / "scripts" / "rust_licenses.py" for folder in (".", "public"))
                  if p.is_file())
    spec = importlib.util.spec_from_file_location("rust_licenses", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.license_text(ROOT / "native" / "Cargo.toml")


def fetch_pyodide(cache):
    """Pyodide の npm のパッケージを取り、ハッシュを確かめて `{ファイル名: 中身}` を返す。"""
    path = cache / f"pyodide-{PYODIDE_VERSION}.tgz"
    if not path.is_file():
        print(f"ダウンロード: {PYODIDE_URL}")
        with urllib.request.urlopen(PYODIDE_URL) as response:
            data = response.read()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    data = path.read_bytes()
    if base64.b64encode(hashlib.sha512(data).digest()).decode() != PYODIDE_SHA512:
        path.unlink()
        raise SystemExit("Pyodide のファイルのハッシュが違います")
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        return {name: archive.extractfile(f"package/{name}").read() for name in PYODIDE_FILES}


def build_wasm():
    subprocess.run(
        ["cargo", "build", "--release", "--locked", "--lib", "--target", TARGET,
         "--manifest-path", str(ROOT / "native" / "Cargo.toml")],
        check=True,
    )
    target = Path(os.environ.get("CARGO_TARGET_DIR") or ROOT / "native" / "target")
    return (target / TARGET / "release" / "resosim_native.wasm").read_bytes()


def app_zip():
    """Python のソース（と実測のシナリオが読むビルド）をまとめた zip。中身が同じなら同じバイト列にする。"""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(SOURCE.rglob("*")):
            if path.suffix not in (".py", ".json") or STATIC in path.parents or "__pycache__" in path.parts:
                continue
            info = zipfile.ZipInfo(path.relative_to(SOURCE).as_posix(), (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, path.read_bytes())
    return out.getvalue()


def card_tags(image_version):
    """URL を貼ったときのカードと、検索結果の説明になる `<meta>`。画像を替えたら URL も変わる（`?v=`。覚えられた古い画像が残らないように）。"""
    tags = [("name", "description", CARD_DESCRIPTION),
            ("property", "og:type", "website"), ("property", "og:site_name", "ResoSim"), ("property", "og:locale", "ja_JP"),
            ("property", "og:url", SITE_URL), ("property", "og:title", CARD_TITLE),
            ("property", "og:description", CARD_DESCRIPTION),
            ("property", "og:image", f"{SITE_URL}card.png?v={image_version}"),
            ("property", "og:image:width", "1200"), ("property", "og:image:height", "630"),
            ("property", "og:image:alt", CARD_TITLE),
            ("name", "twitter:card", "summary_large_image")]
    return "".join(f'<meta {kind}="{key}" content="{html_escape(value)}">\n' for kind, key, value in tags)


def web_index(html, version, pyodide_dir, image_version):
    """exe と同じ `index.html` を Web 版にする（印とカードを付け、サーバーの代わりを先に読み、参照に版を付ける）。"""
    def replace(text, old, new):
        if text.count(old) != 1:
            raise SystemExit(f"index.html に {old!r} が1つだけある前提が崩れています")
        return text.replace(old, new)

    html = replace(html, '<html lang="ja">', '<html lang="ja" data-web="1">')
    html = replace(html, "<title>ResoSim</title>\n", f"<title>{html_escape(CARD_TITLE)}</title>\n{card_tags(image_version)}")
    html = replace(html, 'href="style.css"', f'href="style.css?v={version}"')
    html = replace(
        html, '<script src="app.js">',
        f'<script src="backend.js?v={version}" data-pyodide="{pyodide_dir}/"></script>\n<script src="app.js?v={version}">',
    )
    return replace(html, '<script src="build.js">', f'<script src="build.js?v={version}">')


def assemble(output, wasm, pyodide, rust=""):
    """サイトのファイルを `output` に書く（前の中身は消す）。`rust` は `licenses` に渡すライセンス文。"""
    files = {name: (WEB / name).read_bytes() for name in WEB_FILES}
    files.update({name: (STATIC / name).read_bytes() for name in STATIC_FILES})
    files["app.zip"] = app_zip()
    files["resosim.wasm"] = wasm
    index = (STATIC / "index.html").read_text(encoding="utf-8")
    digest = hashlib.sha256(index.encode("utf-8"))
    for name in sorted(files):
        digest.update(name.encode() + b"\0" + files[name])
    pyodide_dir = f"pyodide-{PYODIDE_VERSION}"
    files["index.html"] = web_index(index, digest.hexdigest()[:12], pyodide_dir,
                                    hashlib.sha256(files["card.png"]).hexdigest()[:12]).encode("utf-8")
    # BOM つき: 文字コードを付けずに配信されると、ブラウザが推測を誤って日本語が化ける
    files["LICENSES.txt"] = licenses(rust).encode("utf-8-sig")
    files.update({f"{pyodide_dir}/{name}": data for name, data in pyodide.items()})
    if output.exists():
        shutil.rmtree(output)
    for name, data in files.items():
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return files


class Handler(http.server.SimpleHTTPRequestHandler):
    """手元で見るための配信。`python -m http.server` はファイルの種類を OS の設定（Windows はレジストリ）から決めるので、
    `.mjs` を JavaScript として返さない PC があり、ブラウザが Web Worker を始めない。ここでは種類を決め打ちにする。"""

    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".mjs": "text/javascript",
        ".json": "application/json", ".wasm": "application/wasm", ".zip": "application/zip", ".txt": "text/plain; charset=utf-8",
    }

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def make_server(directory, port):
    return http.server.ThreadingHTTPServer(
        ("127.0.0.1", port), functools.partial(Handler, directory=str(directory)))


def serve(directory, port):
    if not (directory / "index.html").is_file():
        print(f"{directory} がありません。先に python build_web.py で作ってください", file=sys.stderr)
        return 1
    with make_server(directory, port) as server:
        print(f"http://127.0.0.1:{server.server_address[1]} で開けます（Ctrl+C で止める）", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--pyodide", type=Path, help="展開済みの Pyodide のフォルダ（既定はダウンロードする）")
    parser.add_argument("--serve", type=int, nargs="?", const=8081, metavar="ポート",
                        help="作らずに、作ってある dist/web/ を手元で配信する（既定のポートは 8081）")
    args = parser.parse_args(argv)
    output = ROOT / "dist" / "web"
    if args.serve is not None:
        return serve(output, args.serve)
    if args.pyodide:
        pyodide = {name: (args.pyodide / name).read_bytes() for name in PYODIDE_FILES}
    else:
        pyodide = fetch_pyodide(ROOT / "build" / "web")
    files = assemble(output, build_wasm(), pyodide, rust_license_text())
    print(f"{output}: {len(files)} ファイル・{sum(map(len, files.values())) / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
