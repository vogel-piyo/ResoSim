"""手持ちのモジュールの読み込み。3つの形を受け付ける。

1. **BPSR-ZDPS の書き出し**（外部ツール BPSR-ZDPS がゲームの通信から作る `ModulesSaveData.json`）:

       {"ModulesPackage": {"Items": {
            "13366": {"Uuid": 13366, "Quality": 4,
                      "ModPartLevel": {"Levels": {"1409": 5, "1410": 7, "2405": 7}},
                      "ModNewAttr": {"ModParts": [2405, 1410, 1409], ...}, ...},
            ...}},
        "Mod": {"ModSlots": {...}, "ModInfos": {...}}}

   読むのは個体ごとの `ModNewAttr.ModParts`（効果の id。枠の順）と `ModPartLevel.Levels`（id → リンクレベル）、
   あれば `Quality`。`Uuid` が無ければ `Items` のキーを使う。ほかの項目（`Mod` も）は読まない。
   不要な項目を削ってよく、`{"ModulesPackage": {"Items": ...}}` の外側も省いて `{"Items": ...}` だけでもよい。
   `ModParts` を省いたときは枠の順が分からないので、極を先に、残りをリンクレベルの高い順に並べる
   （合計は同じ。枠の順は品質の規則の確認と表示にしか使わない）。

2. **最小構成**（手で書く形。GUI の保存もこれ）:

       {"modules": {"13366": [[2405, 7], [1410, 7], [1409, 5]], ...}}
       {"modules": {"1": [["極HP吸収", 7], ["幸運", 7], ["会心", 5]], ...}}
       {"modules": {"1": "極HP吸収7 幸運7 会心5", ...}}
       {"modules": ["極HP吸収7 幸運7 会心5", "攻撃速度9 会心6", ...]}

   キーが uuid（並びで書けば 1 からの番号）、値が枠の順の `[効果, リンクレベル]` か、`parse_module_item` と同じ
   「名前＋リンクレベル」を空白で区切った文字列。効果はゲームの id でも名前（表示名・その略・内部の名前。
   `module_item.core_name`）でもよい。品質は枠の数から決まる。

3. **以前の書き出し**（以前の版が書いた形）:

       {"count": 562, "modules": [
           {"uuid": 8192, "quality": 4, "attributes": [{"id": 1113, "value": 2}, ...]}, ...]}

効果はゲームの id で引く（`GAME_IDS`）。品質（4=金・3=紫・2=青）が書いてあれば、枠の数から決まる品質
（`ModuleItem.quality`）と食い違うときにエラーにする。
"""

import json
import re
from dataclasses import dataclass

from game_data.modules.module_item import BLUE, GOLD, PURPLE, ModuleItem, core_name, display_name, is_kiwami


# ゲームの効果の id → パワーコアの名前
GAME_IDS = {
    1110: "strength_boost",
    1111: "agility_boost",
    1112: "intellect_boost",
    1113: "special_damage_boost",
    1114: "elite_strike",
    1205: "special_heal_boost",
    1206: "mastery_heal_boost",
    1307: "magic_resist",
    1308: "physical_resist",
    1407: "chant_focus",
    1408: "attack_speed_focus",
    1409: "crit_focus",
    1410: "luck_focus",
    2104: "kiwami_damage_amp",
    2105: "kiwami_adaptability",
    2204: "kiwami_hp_condense",
    2205: "kiwami_first_aid",       # 极-急救措施 First Aid
    2304: "kiwami_last_stand",
    2404: "kiwami_hp_wave",
    2405: "kiwami_hp_drain",
    2406: "kiwami_luck_crit",       # 极-全队幸暴 Team Luck&Crit
}

GAME_QUALITIES = {4: GOLD, 3: PURPLE, 2: BLUE}

# パワーコアの名前 → ゲームの効果の id
CORE_IDS = {name: part for part, name in GAME_IDS.items()}


@dataclass(frozen=True)
class RawModule:
    """形を問わず読み出した1個（まだ効果の id のまま）。"""

    uuid: object
    parts: tuple          # ((効果の id, リンクレベル), ...) 枠の順
    quality: object = None   # ゲームの品質の数値（無ければ None）


def _save_data_entry(key, entry):
    levels = (entry.get("ModPartLevel") or {}).get("Levels")
    if levels is None:
        raise ValueError(f"uuid {key}: ModPartLevel.Levels がありません")
    levels = {int(part): int(value) for part, value in levels.items()}
    order = (entry.get("ModNewAttr") or {}).get("ModParts")
    if order:
        order = [int(part) for part in order]
        if set(order) != set(levels):
            raise ValueError(f"uuid {key}: ModParts {order} と Levels {sorted(levels)} の効果が合いません")
    else:
        # 枠の順が分からない: 極を先に、残りはリンクレベルの高い順（3枠目の上限5に収まるように）
        order = sorted(levels, key=lambda part: (not is_kiwami(GAME_IDS.get(part, "")), -levels[part]))
    return RawModule(entry.get("Uuid", key), tuple((part, levels[part]) for part in order), entry.get("Quality"))


def raw_modules(data):
    """読み込んだ JSON（3つの形のどれか）→ `RawModule` のリスト（ファイルの順）。

    個体ごとの中身はここでは確かめない（`item_from_raw` が確かめる）。形そのものが分からなければ `ValueError`。
    """
    if not isinstance(data, dict):
        raise ValueError("モジュールの JSON ではありません")
    package = data.get("ModulesPackage", data)
    if isinstance(package, dict) and isinstance(package.get("Items"), dict):
        return [_LazyEntry(key, entry, _save_data_entry) for key, entry in package["Items"].items()]
    modules = data.get("modules")
    if isinstance(modules, dict):
        return [_LazyEntry(key, parts, _minimal_entry) for key, parts in modules.items()]
    if isinstance(modules, list) and all(isinstance(entry, str) for entry in modules):
        return [_LazyEntry(str(index), text, _minimal_entry) for index, text in enumerate(modules, 1)]
    if isinstance(modules, list):
        return [_LazyEntry(None, entry, _legacy_entry) for entry in modules]
    raise ValueError(
        "モジュールの JSON ではありません（セーブデータの \"ModulesPackage\"/\"Items\"、"
        "または \"modules\" が必要です）"
    )


def _part_id(key, part):
    """効果の指定（ゲームの id か名前）→ ゲームの id。"""
    if isinstance(part, int) or (isinstance(part, str) and part.isdigit()):
        return int(part)
    try:
        return CORE_IDS[core_name(part)]
    except ValueError:
        raise ValueError(f"uuid {key}: 知らない効果 {part!r}") from None


def _minimal_entry(key, parts):
    if isinstance(parts, str):
        # "極HP吸収7 幸運7 会心5"（parse_module_item と同じ書き方）
        text, parts = parts, []
        for token in text.split():
            match = re.fullmatch(r"(.+?)(\d+)", token)
            if match is None:
                raise ValueError(f"uuid {key}: 「名前＋リンクレベル」ではない: {token!r}")
            parts.append((match.group(1), match.group(2)))
    return RawModule(key, tuple((_part_id(key, part), int(value)) for part, value in parts))


def _legacy_entry(_key, entry):
    return RawModule(
        entry.get("uuid"),
        tuple((int(a["id"]), int(a["value"])) for a in entry["attributes"]),
        entry.get("quality"),
    )


class _LazyEntry:
    """1個ぶんの読み出しを遅らせる（壊れた個体だけを除けるように、エラーは `resolve` で出す）。"""

    def __init__(self, key, entry, reader):
        self.key, self.entry, self.reader = key, entry, reader

    def resolve(self):
        try:
            return self.reader(self.key, self.entry)
        except ValueError:
            raise
        except (KeyError, TypeError, AttributeError) as error:
            raise ValueError(f"uuid {self.key}: 読めない個体（{error!r}）") from None


def item_from_raw(raw):
    """`RawModule` → `ModuleItem`（`label` は `#uuid`）。"""
    cores = []
    for part, value in raw.parts:
        try:
            name = GAME_IDS[part]
        except KeyError:
            raise ValueError(f"知らない効果の id {part}: uuid {raw.uuid}。`GAME_IDS` に足すこと") from None
        cores.append((name, value))
    item = ModuleItem(tuple(cores), label=f"#{raw.uuid}")
    quality = GAME_QUALITIES.get(raw.quality)
    if quality is not None and quality != item.quality:
        raise ValueError(f"品質 {raw.quality} と枠の数が合わない: {item}")
    return item


def item_from_export(entry):
    """以前の書き出しの1件 → `ModuleItem`。"""
    return item_from_raw(_LazyEntry(None, entry, _legacy_entry).resolve())


def read_inventory(data):
    """JSON → `(読めた [(RawModule, ModuleItem)], 読めなかった個体のエラー文)`。"""
    kept, errors = [], []
    for lazy in raw_modules(data):
        try:
            raw = lazy.resolve()
            kept.append((raw, item_from_raw(raw)))
        except ValueError as error:
            errors.append(str(error))
    return kept, errors


def minimal_json(raws):
    """`RawModule` の並び → 最小構成の JSON の dict。"""
    return {"modules": {str(raw.uuid): [list(part) for part in raw.parts] for raw in raws}}


def named_json(raws):
    """`RawModule` の並び → 効果を表示名で書いた最小構成の JSON の dict（人が読み書きする用）。"""
    return {"modules": {
        str(raw.uuid): " ".join(f"{display_name(GAME_IDS[part])}{value}" for part, value in raw.parts)
        for raw in raws
    }}


def load_inventory(path):
    """ファイル → `ModuleItem` のタプル（ファイルの順）。読めない個体が1つでもあればエラー。"""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    kept, errors = read_inventory(data)
    if errors:
        raise ValueError(f"読めない個体が {len(errors)} 個あります: {errors[0]}")
    return tuple(item for _raw, item in kept)
