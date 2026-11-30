"""GUI が読み書きする場所。

書き込む場所はトップの `paths.py`（ソースならリポジトリ直下の `results/`、exe なら exe の隣の `results/`）。
画面のファイル（`static/`）は読むだけなので、exe の展開先（`sys._MEIPASS`）から読む。
"""

import os
import sys
import time
from pathlib import Path

from paths import data_dir, is_frozen  # noqa: F401（ほかのモジュールがここから引く）


def jobs_dir():
    return data_dir() / "gui_jobs"


def static_dir():
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / "webapp" / "static"
    return Path(__file__).resolve().parent / "static"


def write_text_atomic(path, text, retries=20, interval=0.05):
    """一時ファイルに書いてから置き換える（読む側が書きかけを見ないように）。

    Windows では、別のスレッド・プロセスが置き換え先を開いている間は `os.replace` が拒まれる
    （PermissionError）ので、少し待って何度か試し直す。
    """
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    for attempt in range(retries):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == retries - 1:
                raise
            time.sleep(interval)


def read_text_retrying(path, retries=20, interval=0.05):
    """`write_text_atomic` で書くファイルを読む。

    Windows では、`os.replace` で置き換えている瞬間に開くと拒まれる（PermissionError）ので、
    少し待って何度か試し直す（書く側の `write_text_atomic` と同じ形）。
    """
    path = Path(path)
    for attempt in range(retries):
        try:
            return path.read_text(encoding="utf-8")
        except PermissionError:
            if attempt == retries - 1:
                raise
            time.sleep(interval)
