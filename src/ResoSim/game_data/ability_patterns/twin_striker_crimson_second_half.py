"""炎舞アビリティツリーの後半（29ノード）。

後半は「前半で50ポイント使う」と解放される区分で、前半のいくつかのノードから
枝が伸びてくる。合流（1ノードが複数の親を持つ）を同じインスタンスの共有で表すため、
**定義は葉から根へ向かって並べる**。前半（twin_striker_crimson.py）はこのモジュールが
公開する6つの入口を children に入れる。
"""

from game_data.abilities.twin_striker_crimson import (
    BurnAttack,
    CrimsonResolve,
    CrossRush,
    EruptionFlameDance,
    FallenFlameFate,
    FallingFlameDanceSecond,
    FlameAcceleration,
    FlameAreaSpiritFire,
    FlameChain,
    FlameCrit,
    FlameDanceUltimate,
    FlameFlash,
    InfernoMastery,
    SpiritFireHarvest,
    Starfire,
)
from .ability_node import AbilityNode, SECOND_HALF
from .twin_striker_crimson_stat_nodes import (
    endurance_node,
    fire_atk_node,
    strength_node,
)


def _node(node_id, display_name, ability, children=()):
    return AbilityNode(
        id=node_id,
        display_name=display_name,
        ability=ability,
        children=children,
        section=SECOND_HALF,
    )


def _endurance(node_id, children=()):
    return endurance_node(node_id, children, section=SECOND_HALF)


def _strength(node_id, children=()):
    return strength_node(node_id, children, section=SECOND_HALF)


def _fire_atk(node_id, children=()):
    return fire_atk_node(node_id, children, section=SECOND_HALF)


# ── 耐久力3-1 の系統 ────────────────────────────────────────────────
# 筋力4-1 は 耐久力4-2 / 炎舞一閃 / 炎舞加速 の3つから合流する
CRIMSON_FALLEN_FLAME_FATE = _node(
    "crimson_fallen_flame_fate", "堕炎の宿命", FallenFlameFate(),
)
CRIMSON_STRENGTH_4_1 = _strength(
    "crimson_strength_4_1", (CRIMSON_FALLEN_FLAME_FATE,),
)

CRIMSON_ERUPTION = _node(
    "crimson_eruption", "イラプション［炎舞］", EruptionFlameDance(),
)
CRIMSON_STRENGTH_ERUPTION = _strength(
    "crimson_strength_eruption", (CRIMSON_ERUPTION,),
)

CRIMSON_INFERNO_MASTERY = _node(
    "crimson_inferno_mastery", "業炎の極意", InfernoMastery(),
)
# 火属性攻撃力4-1 は 紅蓮の覚悟 / 炎舞連撃 から合流する
CRIMSON_FIRE_ATK_4_1 = _fire_atk(
    "crimson_fire_atk_4_1", (CRIMSON_INFERNO_MASTERY,),
)

# 炎舞連撃 は 耐久力4-1 / 耐久力4-2 から合流する
CRIMSON_FLAME_CHAIN = _node(
    "crimson_flame_chain", "炎舞連撃", FlameChain(),
    (CRIMSON_FIRE_ATK_4_1, CRIMSON_STRENGTH_ERUPTION),
)

# 耐久力4-2 は クロスラッシュ / 炎舞一閃 から合流する
CRIMSON_ENDURANCE_4_2 = _endurance(
    "crimson_endurance_4_2", (CRIMSON_FLAME_CHAIN, CRIMSON_STRENGTH_4_1),
)

CRIMSON_RESOLVE = _node(
    "crimson_resolve", "紅蓮の覚悟", CrimsonResolve(), (CRIMSON_FIRE_ATK_4_1,),
)
CRIMSON_ENDURANCE_4_1 = _endurance(
    "crimson_endurance_4_1", (CRIMSON_RESOLVE, CRIMSON_FLAME_CHAIN),
)
CRIMSON_CROSS_RUSH = _node(
    "crimson_cross_rush", "クロスラッシュ", CrossRush(),
    (CRIMSON_ENDURANCE_4_1, CRIMSON_ENDURANCE_4_2),
)

CRIMSON_BURN_ATTACK = _node("crimson_burn_attack", "焚攻", BurnAttack())
CRIMSON_FIRE_ATK_BURN_ATTACK = _fire_atk(
    "crimson_fire_atk_burn_attack", (CRIMSON_BURN_ATTACK,),
)

# 入口1: 炎舞破斬 / 火焔奥義 から合流する
CRIMSON_ENDURANCE_3_1 = _endurance(
    "crimson_endurance_3_1", (CRIMSON_FIRE_ATK_BURN_ATTACK, CRIMSON_CROSS_RUSH),
)


# ── 炎舞会心の系統 ──────────────────────────────────────────────────
# 炎舞会心 は 筋力3-1 / 耐久力3-2 から合流する
CRIMSON_FLAME_CRIT = _node("crimson_flame_crit", "炎舞会心", FlameCrit())

# 入口2: 火焔奥義 から
CRIMSON_STRENGTH_3_1 = _strength("crimson_strength_3_1", (CRIMSON_FLAME_CRIT,))
# 入口3: 怒炎狂鋭・一 から
CRIMSON_ENDURANCE_3_2 = _endurance("crimson_endurance_3_2", (CRIMSON_FLAME_CRIT,))


# ── 炎舞一閃の系統 ──────────────────────────────────────────────────
CRIMSON_FLAME_FLASH = _node(
    "crimson_flame_flash", "炎舞一閃", FlameFlash(),
    (CRIMSON_ENDURANCE_4_2, CRIMSON_STRENGTH_4_1),
)
# 入口4: 炎舞エリア・迅速 から
CRIMSON_STRENGTH_3_2 = _strength("crimson_strength_3_2", (CRIMSON_FLAME_FLASH,))


# ── 墜炎ノ舞・弐式の系統 ────────────────────────────────────────────
CRIMSON_STARFIRE = _node("crimson_starfire", "星火", Starfire())
CRIMSON_FLAME_DANCE_ULTIMATE = _node(
    "crimson_flame_dance_ultimate", "炎舞奥義", FlameDanceUltimate(),
)
# 火属性攻撃力4-2 は 炎舞加速 / 筋力4-2 から合流する
CRIMSON_FIRE_ATK_4_2 = _fire_atk(
    "crimson_fire_atk_4_2", (CRIMSON_FLAME_DANCE_ULTIMATE,),
)
# 筋力4-2 は 炎舞加速 / 霊火刈奪 から合流する
CRIMSON_STRENGTH_4_2 = _strength(
    "crimson_strength_4_2", (CRIMSON_FIRE_ATK_4_2, CRIMSON_STARFIRE),
)
CRIMSON_FLAME_ACCELERATION = _node(
    "crimson_flame_acceleration", "炎舞加速", FlameAcceleration(),
    (CRIMSON_STRENGTH_4_1, CRIMSON_FIRE_ATK_4_2, CRIMSON_STRENGTH_4_2),
)
CRIMSON_ENDURANCE_FLAME_ACCELERATION = _endurance(
    "crimson_endurance_flame_acceleration", (CRIMSON_FLAME_ACCELERATION,),
)

# 入口5: 炎舞エリア・迅速 / 炎舞［集中］下の火属性攻撃力 から合流する
CRIMSON_FALLING_FLAME_DANCE_SECOND = _node(
    "crimson_falling_flame_dance_second", "墜炎ノ舞・弐式", FallingFlameDanceSecond(),
    (CRIMSON_ENDURANCE_FLAME_ACCELERATION,),
)


# ── 炎舞エリア・霊火の系統 ──────────────────────────────────────────
CRIMSON_SPIRIT_FIRE_HARVEST = _node(
    "crimson_spirit_fire_harvest", "霊火刈奪", SpiritFireHarvest(),
    (CRIMSON_STRENGTH_4_2,),
)
CRIMSON_ENDURANCE_SPIRIT_FIRE_HARVEST = _endurance(
    "crimson_endurance_spirit_fire_harvest", (CRIMSON_SPIRIT_FIRE_HARVEST,),
)

# 入口6: 炎舞［集中］下の筋力 から
CRIMSON_FLAME_AREA_SPIRIT_FIRE = _node(
    "crimson_flame_area_spirit_fire", "炎舞エリア・霊火", FlameAreaSpiritFire(),
    (CRIMSON_ENDURANCE_SPIRIT_FIRE_HARVEST,),
)
