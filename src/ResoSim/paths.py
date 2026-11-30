"""書き込むデータの置き場所（GUI のジョブ・保存したビルド・ローテーションのプール）。

ソースから動かすときはリポジトリ直下の `results/`（git では追跡しない）、exe にまとめたときは
exe と同じフォルダの `results/` に書く（exe の中のファイルは展開先にあり、`__file__` から数えた
場所に書くと exe を作り直したときに消える）。環境変数 `RESOSIM_DATA_DIR` で差し替えられる。
"""

import os
import sys
from pathlib import Path


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def data_dir():
    override = os.environ.get("RESOSIM_DATA_DIR")
    if override:
        return Path(override)
    if is_frozen():
        return Path(sys.executable).resolve().parent / "results"
    return Path(__file__).resolve().parents[2] / "results"
