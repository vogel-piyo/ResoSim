"""画面で作って保存する「最適化の条件」（1つ1ファイルの JSON。`results/gui_conditions/`）。

最適化の条件は、最適化で動かしてよい範囲と評価の条件の組で、出発点のビルドとは別に持つ
（コードのプリセット `optimizer/presets.py` の `Preset` は出発点と条件を一緒に持つ）。
**保存する条件はプリセットに依存しない**: どのジョブ・シーズンの条件か（`scope`。`service.scope_of`）と、
次の値をすべて書いて持つ（プリセットを元に作るときも値を写すだけで、後でプリセットを変えても条件は変わらない）。

| キー | 中身 | `optimize.py` の引数 |
|---|---|---|
| `levels` | 装備の種別 → レベルの上限（書いた種別だけが候補。必須） | `--levels` |
| `keep_gear` | 装備の種別・品質・完成度を出発点のまま変えない（True のときだけ書く） | `--keep-gear` |
| `no_auto_assist` | ローテーションの最適化がオートアシストの手を新しく足さない（True のときだけ書く。出発点の手は残る） | `--no-auto-assist` |
| `gem_grade` / `gem_rarities` | 刻印の等級・レア度（必須） | `--gem-grade` / `--gem-rarity` |
| `imagines` | イマジンの組を固定（2体。None なら固定しない） | `--imagines` |
| `imagine_rarities` / `imagine_slots` | イマジンのレア度・2枠のレア度の組（どちらも無ければ全部のレア度） | `--imagine-rarity` / `--imagine-slots` |
| `imagine_excluded` | 候補に含めないイマジン（名前の並び） | `--imagine-exclude` |
| `imagine_refine_all` / `imagine_refines` | イマジンの凸（全部・個別。書いていなければ5凸） | `--imagine-refine` |
| `allies` | 味方のバフ | `--allies` |
| `battle` | 戦闘の条件（None なら出発点のビルドのまま） | `--battle` |

**手順は持たない**: 最適化のジョブは画面の指定を `service.optimize_argv` で引数に直すだけで、
保存した条件もその指定の一部として送られる。保存するときも同じ関数で確かめる（組めない条件を残さない）。
以前の形（プリセットの名前 `base` ＋変えたものだけ）で保存した条件は、読むときにそのプリセットの値を
写した形へ直して書き戻す（`migrate`。以後はプリセットを見ない）。
"""

import json
import os
import re
import time
from pathlib import Path

from webapp.paths import read_text_retrying, write_text_atomic

CONDITION_FIELDS = (
    "levels", "keep_gear", "no_auto_assist", "gem_grade", "gem_rarities", "imagines", "imagine_rarities", "imagine_slots",
    "imagine_refine_all", "imagine_refines", "imagine_excluded", "allies", "battle",
)


def normalize(condition):
    """画面の条件を保存する形にする（知らないキーは捨てる）。誤りは ValueError。"""
    from webapp import service

    if not isinstance(condition, dict):
        raise ValueError("最適化の条件の形が正しくありません")
    cleaned = {"scope": condition.get("scope")}
    for key in CONDITION_FIELDS:
        if condition.get(key) is not None:
            cleaned[key] = condition[key]
    for key in ("keep_gear", "no_auto_assist"):
        if not cleaned.get(key):
            cleaned.pop(key, None)
        else:
            cleaned[key] = True
    if cleaned.get("levels") is not None:
        cleaned["levels"] = {k: int(v) for k, v in cleaned["levels"].items() if v not in (None, "")}
    # 最適化の引数に直せること（範囲・イマジン・刻印・レベル・味方・戦闘の条件の誤りはここで出る）
    service.optimize_argv(request_fields(cleaned), start_file="start.pkl")
    return cleaned


def migrate(condition):
    """以前の形（`base`＝プリセットの名前と、そこから変えたものだけ）→ すべての値を書いた形。

    書いていなかった値はそのプリセットの今の値で埋める。直せなければ ValueError。
    """
    from webapp import service

    if "scope" in condition or "base" not in condition:
        return condition
    filled = service.preset_condition(condition["base"])
    for key in CONDITION_FIELDS:
        if condition.get(key) is not None:
            filled[key] = condition[key]
    if condition.get("imagines") or condition.get("imagine_slots"):
        filled.pop("imagine_rarities", None)
    if condition.get("imagine_rarities") is not None:
        filled.pop("imagine_slots", None)   # `--imagine-rarity` はプリセットの2枠の組を外していた
    return filled


def request_fields(condition):
    """保存した条件 → 最適化の指定（`optimize_argv` の request）に足すもの。"""
    fields = {k: v for k, v in condition.items() if k in CONDITION_FIELDS}
    fields["scope"] = condition.get("scope")
    return fields


class ConditionStore:
    """名前を付けて保存した最適化の条件。"""

    def __init__(self, root):
        self.root = Path(root)

    def _path(self, condition_id):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", condition_id or ""):
            raise ValueError("最適化の条件の id が正しくありません")
        return self.root / f"{condition_id}.json"

    def list(self):
        if not self.root.is_dir():
            return []
        items = []
        for path in self.root.glob("*.json"):
            try:
                data = self._read(path)
            except (OSError, ValueError):
                continue
            items.append({"id": path.stem, **data})
        return sorted(items, key=lambda item: item.get("saved") or 0, reverse=True)

    def load(self, condition_id):
        path = self._path(condition_id)
        if not path.is_file():
            raise ValueError(f"最適化の条件が見つかりません: {condition_id}")
        return self._read(path)

    def _read(self, path):
        """読む。以前の形の条件ならプリセットの値を写した形へ直して書き戻す。"""
        data = json.loads(read_text_retrying(path))
        condition = data.get("condition") or {}
        if "scope" not in condition and "base" in condition:
            data["condition"] = migrate(condition)
            self._write(path, data)
        return data

    def _write(self, path, record):
        self.root.mkdir(parents=True, exist_ok=True)
        write_text_atomic(path, json.dumps(record, ensure_ascii=False, indent=2))

    def save(self, name, condition, condition_id=None):
        name = (name or "").strip()
        if not name:
            raise ValueError("最適化の条件に名前を付けてください")
        cleaned = normalize(condition)
        if condition_id is None:
            condition_id = time.strftime("%Y%m%d-%H%M%S-") + os.urandom(3).hex()
        record = {"name": name, "saved": time.time(), "condition": cleaned}
        self._write(self._path(condition_id), record)
        return {"id": condition_id, **record}

    def delete(self, condition_id):
        path = self._path(condition_id)
        if path.is_file():
            path.unlink()
