"""GUI を exe にまとめる（PyInstaller。Windows で動かす）。

    pip install pyinstaller pywebview
    python build_exe.py            # → dist/ResoSim/ResoSim.exe（フォルダごと配る）
    python build_exe.py --console  # コンソールつき（起動のエラーを見たいとき）

1ファイルの exe（`--onefile`）にしないのは、ジョブのたびに exe 自身を別プロセスで起動し
（`gui.py --job`）、最適化はさらに全コアぶんのワーカーを起動するため。1ファイルだと起動のたびに
一時フォルダへ展開し直すので遅い。

ソースには `__init__.py` が無い（名前空間パッケージ）ので、PyInstaller の解析に任せず
`src/ResoSim` の下のモジュールをすべて hidden import に並べる。画面のファイル（`webapp/static`）と実測のシナリオが読むビルド（`scenarios/measured_builds`）は
データとして入れる。書き込むもの（ジョブ・保存したビルド・ローテーションのプール）は exe の隣の
`results/` に置かれる（`src/ResoSim/paths.py`）。PyInstaller は出力先のフォルダを丸ごと消してから書くので、
`build/dist/` に作ってから、`dist/ResoSim/` の同じ名前のもの（exe と `_internal`）だけを入れ替える
（`results/` は残る。ビルドに失敗したとき・ResoSim が起動中のときは、今の exe がそのまま残る）。

Rust の戦闘（`native/`）を先にビルドしておくと（`cd native; cargo build --release`）、その DLL も入れる
（最適化の評価が速くなる。無ければ Python で回るだけ）。
"""

import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "src" / "ResoSim"
PACKAGES = ("engine", "game_data", "model", "native_sim", "optimizer", "scenarios", "webapp")
NATIVE_DLL = ROOT / "native" / "target" / "release" / "resosim_native.dll"
SCRIPTS = ("paths", "version", "optimize", "imprint_values", "module_values", "gem_plan", "main")


def modules():
    found = list(SCRIPTS)
    for package in PACKAGES:
        for path in sorted((SOURCE / package).rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            parts = path.relative_to(SOURCE).with_suffix("").parts
            found.append(".".join(parts))
    return found


def install(built, target):
    """`built` の中身を `target` へ移す。同じ名前のものは入れ替え、`target` にだけあるもの（`results/`）には触らない。

    前のものは名前を変えてよけておき、途中で失敗したら元に戻す。使用中のもの（起動中の exe など）があれば、
    何も変えずに PermissionError にする。
    """
    target.mkdir(parents=True, exist_ok=True)
    items = sorted(built.iterdir())
    for item in items:
        _check_unused(target / item.name)
    replaced, added = [], []
    try:
        for item in items:
            place, aside = target / item.name, target / f"{item.name}.old"
            _remove(aside)
            if place.exists():
                place.rename(aside)
                replaced.append((place, aside))
        for item in items:
            added.append(target / item.name)
            shutil.move(item, target / item.name)
    except OSError:
        for place in added:
            _remove(place)
        for place, aside in replaced:
            aside.rename(place)
        raise
    for _, aside in replaced:
        _remove(aside)


def _check_unused(path):
    """Windows は使用中の exe・DLL でも名前は変えられ、消せないだけなので、書き込みで開けるかを先に確かめる。"""
    for file in [path] if path.is_file() else path.rglob("*"):
        if file.is_file():
            with open(file, "r+b"):
                pass


def _remove(path):
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def main(argv):
    import PyInstaller.__main__

    console = "--console" in argv
    args = [
        str(SOURCE / "gui.py"),
        "--name", "ResoSim",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--console" if console else "--windowed",
        "--paths", str(SOURCE),
        "--distpath", str(ROOT / "build" / "dist"),
        "--workpath", str(ROOT / "build"),
        "--specpath", str(ROOT / "build"),
        "--add-data", f"{SOURCE / 'webapp' / 'static'}{os.pathsep}webapp/static",
        "--add-data", f"{SOURCE / 'scenarios' / 'measured_builds'}{os.pathsep}scenarios/measured_builds",
        # 標準ライブラリ以外で使うのは pywebview だけ（無ければブラウザで開く）
        "--collect-submodules", "webview",
    ]
    if NATIVE_DLL.exists():
        args += ["--add-binary", f"{NATIVE_DLL}{os.pathsep}."]
    else:
        print(f"Rust の DLL が無いので入れない（{NATIVE_DLL}）。最適化は Python で回る")
    for name in modules():
        args += ["--hidden-import", name]
    target = ROOT / "dist" / "ResoSim"
    try:
        # 数分かけて作ってから止まらないように、作る前にも確かめる
        for name in ("ResoSim.exe", "_internal"):
            _check_unused(target / name)
        PyInstaller.__main__.run(args)
        install(ROOT / "build" / "dist" / "ResoSim", target)
    except PermissionError as error:
        print(f"\n入れ替えられませんでした（今の exe はそのままです）。ResoSim を閉じてから、もう一度実行してください: {error}")
        return 1
    print(f"\n-> {target / 'ResoSim.exe'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
