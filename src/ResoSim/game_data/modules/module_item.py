"""モジュール個体（効果の枠を持つ1個）と、装備する一式。

`Module`（`module.py`）は「効果1種とその合計リンクレベル」で、計算はその形で行う。
ここはその手前の**選択**——ゲームで手に入るモジュール1個と、装備する最大5個——を表し、
`totals()` で効果ごとの合計に直して `CharacterBuilder.module` へ渡す
（装備の「選択と数値を分ける」と同じ考え方）。

ゲームの規則:

| 品質 | 枠 | 各枠のリンクレベルの上限 | 極 |
|---|---|---|---|
| 金 `gold` | 3 | 10 / 10 / 5 | 1枠目にだけ出る |
| 紫 `purple` | 2 | 10 / 10 | 出ない |
| 青 `blue` | 1 | 10 | 出ない |

- 1個の中で効果は重複しない
- 装備できるのは5個まで。同じ効果のリンクレベルは全モジュールぶん足される

品質は枠の数で決まる（3枠なら金）。極かどうかは名前の `kiwami_` で判定する。

手で書くための短い表記を受け付ける（`parse_module_item("極ダメ10 会心2 筋力5")`）。
名前は表示名（`筋力強化`）・その略（`筋力`・`攻撃速度`・`極ダメージ増強`）・`ALIASES` の
短縮形・内部の名前（`strength_boost`）のどれでもよい。
"""

import re
from dataclasses import dataclass

from game_data.modules.registry import MODULE_REGISTRY


MAX_EQUIPPED = 5

GOLD = "gold"
PURPLE = "purple"
BLUE = "blue"

# 品質 → 各枠のリンクレベルの上限
SLOT_CAPS = {
    GOLD: (10, 10, 5),
    PURPLE: (10, 10),
    BLUE: (10,),
}
QUALITY_BY_SLOTS = {len(caps): quality for quality, caps in SLOT_CAPS.items()}
QUALITY_NAMES = {GOLD: "金", PURPLE: "紫", BLUE: "青"}

# 表示名から自動で作る略（`_auto_aliases`）に足す短縮形
ALIASES = {
    "極ダメ": "kiwami_damage_amp",
    "極増強": "kiwami_damage_amp",
    "攻速": "attack_speed_focus",
    "特攻": "special_damage_boost",
    "特効": "special_damage_boost",
    "極幸会": "kiwami_luck_crit",
    "特効ダメージ強化": "special_damage_boost",   # 以前の表示名
    "特効回復強化": "special_heal_boost",         # 以前の表示名
    "特効回復": "special_heal_boost",
    "精鋭": "elite_strike",
    "適応": "kiwami_adaptability",
    "適応力": "kiwami_adaptability",
    "極適応": "kiwami_adaptability",
    "凝縮": "kiwami_hp_condense",
    "極凝縮": "kiwami_hp_condense",
    "応急": "kiwami_first_aid",
    "極応急": "kiwami_first_aid",
    "極・急救措置": "kiwami_first_aid",          # 以前の表示名
    "救急": "kiwami_first_aid",
    "急救": "kiwami_first_aid",
    "極救急": "kiwami_first_aid",
    "極急救": "kiwami_first_aid",
    "絶境": "kiwami_last_stand",
    "極絶境": "kiwami_last_stand",
    "変動": "kiwami_hp_wave",
    "極変動": "kiwami_hp_wave",
    "吸収": "kiwami_hp_drain",
    "極吸収": "kiwami_hp_drain",
    "幸運会心": "kiwami_luck_crit",
}


def is_kiwami(core_name):
    return core_name.startswith("kiwami_")


def _auto_aliases(core):
    display = core.display_name
    names = {core.name, display, display.replace("・", "")}
    if display.startswith("集中・"):
        names.add(display[len("集中・"):])
    if display.endswith("強化"):
        names.add(display[:-len("強化")])
    return names


def _build_alias_table():
    table = {}
    for core in MODULE_REGISTRY:
        for alias in _auto_aliases(core):
            if table.get(alias, core.name) != core.name:
                raise ValueError(f"モジュールの略称 {alias!r} が重複している")
            table[alias] = core.name
    for alias, name in ALIASES.items():
        if table.get(alias, name) != name:
            raise ValueError(f"モジュールの略称 {alias!r} が重複している")
        table[alias] = name
    return table


_ALIAS_TABLE = _build_alias_table()
_DISPLAY_NAMES = {core.name: core.display_name for core in MODULE_REGISTRY}


def core_name(spec):
    """略称・表示名・内部の名前 → 内部の名前。"""
    try:
        return _ALIAS_TABLE[spec]
    except KeyError:
        raise ValueError(
            f"Unknown module core: {spec!r}. available: {sorted(_DISPLAY_NAMES)}"
        ) from None


def display_name(name):
    return _DISPLAY_NAMES[name]


@dataclass(frozen=True)
class ModuleItem:
    """モジュール1個。`cores` は枠の順（1枠目から）の `(効果の名前, リンクレベル)`。"""

    cores: tuple
    label: str = ""

    def __post_init__(self):
        object.__setattr__(
            self, "cores", tuple((core_name(name), level) for name, level in self.cores)
        )
        self.validate()

    @property
    def quality(self):
        return QUALITY_BY_SLOTS.get(len(self.cores))

    @property
    def link_level(self):
        return sum(level for _, level in self.cores)

    def validate(self):
        if self.quality is None:
            raise ValueError(f"モジュールの枠は1〜3つ: {self}")
        names = [name for name, _ in self.cores]
        if len(set(names)) != len(names):
            raise ValueError(f"1個のモジュールの中で効果が重複している: {self}")
        for index, ((name, level), cap) in enumerate(zip(self.cores, SLOT_CAPS[self.quality])):
            if not 1 <= level <= cap:
                raise ValueError(
                    f"{index + 1}枠目（{display_name(name)}）のリンクレベル {level} は"
                    f" {QUALITY_NAMES[self.quality]}品質の上限 1〜{cap} の外: {self}"
                )
            if is_kiwami(name) and (self.quality != GOLD or index != 0):
                raise ValueError(f"極は金品質の1枠目にしか出ない: {self}")

    def __str__(self):
        body = " ".join(f"{display_name(name)}{level}" for name, level in self.cores)
        return f"{self.label}: {body}" if self.label else body


def parse_module_item(text, label=""):
    """`"極ダメ10 会心2 筋力5"` → `ModuleItem`（空白区切りで「名前＋数字」を枠の順に）。"""
    cores = []
    for token in text.split():
        match = re.fullmatch(r"(.+?)(\d+)", token)
        if match is None:
            raise ValueError(f"「名前＋リンクレベル」ではない: {token!r}（{text!r}）")
        cores.append((match.group(1), int(match.group(2))))
    return ModuleItem(tuple(cores), label=label)


def module_totals(items):
    """装備するモジュールの一式 → 効果ごとの合計リンクレベル（初めて出た順）。

    `CharacterBuilder.module(name, 合計)` へそのまま渡せる `((名前, 合計), ...)` を返す。
    """
    items = tuple(items)
    if len(items) > MAX_EQUIPPED:
        raise ValueError(f"モジュールは{MAX_EQUIPPED}個まで（{len(items)}個）")
    totals = {}
    for item in items:
        for name, level in item.cores:
            totals[name] = totals.get(name, 0) + level
    return tuple(totals.items())
