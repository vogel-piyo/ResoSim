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
`results/` に置かれる（`src/ResoSim/paths.py`）。

Rust の戦闘（`native/`）を先にビルドしておくと（`cd native; cargo build --release`）、その DLL も入れる
（最適化の評価が速くなる。無ければ Python で回るだけ）。
"""

import os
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
        "--distpath", str(ROOT / "dist"),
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
    PyInstaller.__main__.run(args)
    print(f"\n-> {ROOT / 'dist' / 'ResoSim' / 'ResoSim.exe'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
