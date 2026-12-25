"""見つかったローテーションをファイルに貯め、次の最適化の出発点の候補にする。

ローテーションは1手ずつ登るので、回ごと・組ごとに行き着く局所最適が大きく違う
。`Optimizer(rotation_pool=...)` は渡されたローテーションを登る前に
測り直すので、過去の回で見つかったものを渡すほど悪い局所最適に止まりにくい。

ファイルはテンプレートごとの JSON（`results/rotation_pool/<テンプレート>.json`。リポジトリの
直下で、git では追跡しない）。新しいものほど後ろに並び、`MAX_POOL` 本を超えたら古いものから
捨てる（出発点の選び直しは全部を測るので、増えすぎると重くなる）。
"""

import json
from pathlib import Path

from paths import data_dir
from scenarios.rotation_script import RotationScript


MAX_POOL = 40


POOL_NAME = r"[A-Za-z0-9_@.\-]{1,80}"


def pool_dir():
    # exe にまとめたときは exe の隣の `results/`（`paths.data_dir`）
    return data_dir() / "rotation_pool"


def pool_path(template_name):
    return pool_dir() / f"{template_name}.json"


def resolve_pool(spec, template_name):
    """`--rotation-pool` の指定 → ファイル。None なら既定（テンプレートごと）、名前ならプールの置き場の
    `<名前>.json`、`/` を含むか `.json` で終わればそのパス。"""
    import re

    if spec is None or spec == "":
        return pool_path(template_name)
    if "/" in spec or "\\" in spec or spec.endswith(".json"):
        return Path(spec)
    if not re.fullmatch(POOL_NAME, spec):
        raise ValueError(f"ローテーションのプールの名前が正しくありません: {spec}")
    return pool_path(spec)


def pool_names():
    """置き場にあるプールの名前と本数（GUI の選択肢）。"""
    folder = pool_dir()
    if not folder.is_dir():
        return []
    return [{"name": path.stem, "count": len(load_pool(path))} for path in sorted(folder.glob("*.json"))]


def _tuples(value):
    """JSON の入れ子のリストをタプルに戻す（条件付きの手順は手順の中に条件・手順を持つ）。"""
    if isinstance(value, list):
        return tuple(_tuples(v) for v in value)
    return value


def _decode(item):
    return RotationScript(
        tuple(_tuples(step) for step in item["steps"]), item["loop_from"],
    )


def _lists(value):
    if isinstance(value, tuple):
        return [_lists(v) for v in value]
    return value


def _encode(script):
    return {"steps": [_lists(step) for step in script.steps], "loop_from": script.loop_from}


def load_pool(path):
    """ファイルのローテーション（無ければ空）。"""
    path = Path(path)
    if not path.exists():
        return []
    return decode_pool(path.read_text(encoding="utf-8"))


def decode_pool(text):
    """プールのファイルの中身 → ローテーションの並び。"""
    return [_decode(item) for item in json.loads(text)]


def save_pool(path, scripts, limit=MAX_POOL):
    """ファイルのものに `scripts` を足して書き戻す（重複は後ろへ寄せ、古いものから捨てる）。"""
    path = Path(path)
    merged = [s for s in load_pool(path) if s not in scripts] + list(dict.fromkeys(scripts))
    merged = merged[-limit:]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps([_encode(s) for s in merged], ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )
    return merged
