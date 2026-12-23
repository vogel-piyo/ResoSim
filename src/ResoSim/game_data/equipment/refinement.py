"""精錬（装備の部位ごとのレベル。Lv0〜30）。

精錬は**部位**が持つレベルで、着けている装備とは別に持つ（装備を替えてもレベルは残る）。
そのため `Equipment`（選択）には入れず、`CharacterBuilder.refinement(部位, レベル)`・
`BuildSpec.refinement`（`((部位, レベル), ...)`）で持ち、最適化は動かさない（付いて回る）。

1レベルごとの量（Lv1〜20 / Lv21〜30）と、節目（Lv5・10・15・20 / Lv25・30）に届いたときの追加:

| 部位 | 効果 | Lv1〜20 | Lv21〜30 | Lv5・10・15・20 | Lv25・30 | Lv30 の合計 |
|---|---|---|---|---|---|---|
| 武器 | 精錬攻撃力 | +4 | +6 | +12 | +18 | 224 |
| 耳飾り・首飾り・指輪・護符 | 精錬攻撃力 | +2 | +3 | +6 | +9 | 112 |
| 武器（魔法のジョブ） | 精錬攻撃力 | +5 | +7 | +15 | +21 | 272 |
| 耳飾り・首飾り・指輪・護符（魔法のジョブ） | 精錬攻撃力 | +3 | +4 | +9 | +12 | 160 |
| 頭部・胴部・腕部・脚部・腕輪（左右） | 精錬防御力 / 耐久力 | +10 / +20 | +15 / +30 | +30 / +60 | +45 / +90 | 560 / 1120 |

精錬攻撃力はジョブの攻撃の種類で 物理（`atk_refinement`）/ 魔法（`matk_refinement`）へ入る（ゲーム内の表示は
「精錬物攻」「精錬魔攻」。量も違う）。耐久力は装備の耐久力と同じ `endurance_gear`
（HP の計算に使わない）、精錬防御力は `refinement_defense`（ダメージの計算に使わない。保持だけ）。
**部位に装備が無ければ効かない**（レベルは残る）。S4双炎型の護符あり・なしの測定（F3）で、護符を外すと
攻撃力に比例しない部分も減っていた（鬼火の比 1.1223 が攻撃力の比 約1.119 より大きい）。

**精錬物攻・精錬魔攻には下限 290 がある**（`with_attack_floor`。ゲーム内で確認）: 基礎値と部位の精錬の合計が満たなければ
290 になる。精錬ノードなどの+%はその後に掛かる。
"""

from game_data.equipment import fields
from game_data.equipment.equipment_slot import EquipmentSlot

MAX_REFINEMENT_LEVEL = 30
# 精錬物攻・精錬魔攻の下限
REFINEMENT_ATTACK_FLOOR = 290

# 段の境目（このレベルまでが前半の量）と節目
_FIRST_HALF_END = 20
_FIRST_MILESTONES = (5, 10, 15, 20)
_SECOND_MILESTONES = (25, 30)

# 部位の系統 → ((フィールド, (前半の1レベル, 後半の1レベル, 前半の節目, 後半の節目)), ...)
_WEAPON = ((fields.REFINEMENT_ATTACK, (4, 6, 12, 18)),)
_ACCESSORY = ((fields.REFINEMENT_ATTACK, (2, 3, 6, 9)),)
# 魔法のジョブの精錬攻撃力（精錬魔攻）
_MAGIC_WEAPON = ((fields.REFINEMENT_ATTACK, (5, 7, 15, 21)),)
_MAGIC_ACCESSORY = ((fields.REFINEMENT_ATTACK, (3, 4, 9, 12)),)
_MAGIC_TABLES = {_WEAPON: _MAGIC_WEAPON, _ACCESSORY: _MAGIC_ACCESSORY}
_ARMOR = (("refinement_defense", (10, 15, 30, 45)), ("endurance_gear", (20, 30, 60, 90)))

_SLOT_TABLES = {
    EquipmentSlot.WEAPON: _WEAPON,
    EquipmentSlot.EARRING: _ACCESSORY,
    EquipmentSlot.NECKLACE: _ACCESSORY,
    EquipmentSlot.RING: _ACCESSORY,
    EquipmentSlot.CHARM: _ACCESSORY,
    EquipmentSlot.HEAD: _ARMOR,
    EquipmentSlot.BODY: _ARMOR,
    EquipmentSlot.ARMS: _ARMOR,
    EquipmentSlot.LEGS: _ARMOR,
    EquipmentSlot.BRACELET_LEFT: _ARMOR,
    EquipmentSlot.BRACELET_RIGHT: _ARMOR,
}


def _total(level, per_first, per_second, milestone_first, milestone_second):
    first = min(level, _FIRST_HALF_END)
    second = max(level - _FIRST_HALF_END, 0)
    return (
        first * per_first + second * per_second
        + milestone_first * sum(1 for m in _FIRST_MILESTONES if level >= m)
        + milestone_second * sum(1 for m in _SECOND_MILESTONES if level >= m)
    )


def check_level(slot, level):
    if not isinstance(level, int) or isinstance(level, bool) or not 0 <= level <= MAX_REFINEMENT_LEVEL:
        raise ValueError(
            f"{EquipmentSlot.coerce(slot).display_name}: 精錬のレベルは 0〜{MAX_REFINEMENT_LEVEL} の整数 (given {level!r})"
        )
    return level


def normalize_refinement(levels):
    """`{部位: レベル}` か `((部位, レベル), ...)` → 部位の表示順に並べた `((部位の id, レベル), ...)`（0 は除く）。

    `BuildSpec.refinement` の形。同じ内容なら同じタプルになる（比較・キャッシュのキー）。
    """
    from game_data.equipment.equipment_slot import EQUIPMENT_SLOTS

    pairs = levels.items() if isinstance(levels, dict) else (levels or ())
    result = {}
    for slot, level in pairs:
        slot = EquipmentSlot.coerce(slot)
        if isinstance(level, float) and level.is_integer():
            level = int(level)
        if isinstance(level, str) and level.strip().isdigit():
            level = int(level)
        if slot in result:
            raise ValueError(f"{slot.display_name}: 精錬のレベルが2つある")
        result[slot] = check_level(slot, level)
    return tuple((slot.value, result[slot]) for slot in EQUIPMENT_SLOTS if result.get(slot))


def refinement_values(slot, level, damage_type="physical"):
    """部位の精錬レベル → `{フィールド: 量}`。精錬攻撃力は `fields.REFINEMENT_ATTACK` のまま返す
    （量は `damage_type`＝"physical"/"magic" で違う）。"""
    slot = EquipmentSlot.coerce(slot)
    check_level(slot, level)
    table = _SLOT_TABLES[slot]
    if damage_type == "magic":
        table = _MAGIC_TABLES.get(table, table)
    return {
        field: _total(level, *steps)
        for field, steps in table
        if level
    }


def refinement_contributions(levels, job):
    """`{部位: レベル}` の合計を、ジョブの攻撃の種類で行き先を決めた `{フィールド: 量}` にする。"""
    attack_field = "atk_refinement" if job.damage_type == "physical" else "matk_refinement"
    total = {}
    for slot, level in levels.items():
        for field, value in refinement_values(slot, level, job.damage_type).items():
            if field == fields.REFINEMENT_ATTACK:
                field = attack_field
            total[field] = total.get(field, 0) + value
    return total


def with_attack_floor(stat):
    """精錬物攻・精錬魔攻を下限まで引き上げた `CharacterStat`（足りていれば渡されたものをそのまま返す）。"""
    from dataclasses import replace

    raised = {
        name: REFINEMENT_ATTACK_FLOOR
        for name in ("atk_refinement", "matk_refinement") if getattr(stat, name) < REFINEMENT_ATTACK_FLOOR
    }
    return replace(stat, **raised) if raised else stat
