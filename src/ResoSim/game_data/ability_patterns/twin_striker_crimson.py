"""炎舞（Twin Striker Crimson）アビリティツリー。

ゲーム内の最上部にある「炎舞型」と、その上の共通アビリティツリー前半は、炎舞の型を
選べば必ず取るものなので木には載せず Job.passives に置いてある
（game_data/job_passives/twin_striker_crimson.py）。そのぶんのポイント
（共通30 + 炎舞型1 = 31）は fixed_first_half_points が持つ。
したがってこの木の roots は炎舞型の直下にある3本の耐久力ノードになる。

後半（twin_striker_crimson_second_half.py）と同じく、合流を同じインスタンスの共有で
表すため **定義は葉から根へ向かって並べる**。前半のいくつかのノードは後半の入口を
children に持つ。
"""

from game_data.abilities.twin_striker_crimson import (
    BurningCharge,
    CrimsonImpactCombo,
    EndingFlame,
    FallingFlameDanceFirst,
    FlameAreaHaste,
    FlameArmorBreak,
    FlameBreakingSlash,
    FlameContract,
    FlameFocus,
    FlameSecretArt,
    MultiFlameSlash,
    RagingFlameEdge1,
    RagingFlameEdge2,
    SoulFlame,
)
from .ability_node import AbilityNode
from .ability_pattern import AbilityPattern
from .twin_striker_crimson_second_half import (
    CRIMSON_ENDURANCE_3_1,
    CRIMSON_ENDURANCE_3_2,
    CRIMSON_FALLING_FLAME_DANCE_SECOND,
    CRIMSON_FLAME_AREA_SPIRIT_FIRE,
    CRIMSON_STRENGTH_3_1,
    CRIMSON_STRENGTH_3_2,
)
from .twin_striker_crimson_stat_nodes import (
    endurance_node as _endurance,
    fire_atk_node as _fire_atk,
    strength_node as _strength,
)


def _node(node_id, display_name, ability, children=()):
    return AbilityNode(
        id=node_id, display_name=display_name, ability=ability, children=children,
    )


# ── 耐久力1-1 の系統 ────────────────────────────────────────────────
CRIMSON_MULTI_FLAME_SLASH = _node(
    "crimson_multi_flame_slash", "多重炎斬", MultiFlameSlash(),
)
CRIMSON_STRENGTH_MULTI_FLAME_SLASH = _strength(
    "crimson_strength_multi_flame_slash", (CRIMSON_MULTI_FLAME_SLASH,),
)
CRIMSON_FLAME_BREAKING_SLASH = _node(
    "crimson_flame_breaking_slash", "炎舞破斬", FlameBreakingSlash(),
    (CRIMSON_ENDURANCE_3_1,),
)
CRIMSON_ENDURANCE_FLAME_ARMOR_BREAK = _endurance(
    "crimson_endurance_flame_armor_break",
    (CRIMSON_STRENGTH_MULTI_FLAME_SLASH, CRIMSON_FLAME_BREAKING_SLASH),
)
CRIMSON_FLAME_ARMOR_BREAK = _node(
    "crimson_flame_armor_break", "炎舞破甲", FlameArmorBreak(),
    (CRIMSON_ENDURANCE_FLAME_ARMOR_BREAK,),
)
CRIMSON_STRENGTH_FLAME_ARMOR_BREAK = _strength(
    "crimson_strength_flame_armor_break", (CRIMSON_FLAME_ARMOR_BREAK,),
)
CRIMSON_BURNING_CHARGE = _node(
    "crimson_burning_charge", "バーニングチャージ", BurningCharge(),
    (CRIMSON_STRENGTH_FLAME_ARMOR_BREAK,),
)
CRIMSON_ENDURANCE_1_1 = _endurance(
    "crimson_endurance_1_1", (CRIMSON_BURNING_CHARGE,),
)


# ── 耐久力1-2 の系統 ────────────────────────────────────────────────
CRIMSON_FLAME_CONTRACT = _node(
    "crimson_flame_contract", "炎の契約", FlameContract(),
)
CRIMSON_STRENGTH_FLAME_CONTRACT = _strength(
    "crimson_strength_flame_contract", (CRIMSON_FLAME_CONTRACT,),
)
CRIMSON_ENDING_FLAME = _node(
    "crimson_ending_flame", "終焉の焔", EndingFlame(),
    (CRIMSON_STRENGTH_FLAME_CONTRACT,),
)
# 耐久力2-1 は 怒炎狂鋭・二 の下の 筋力 / 炎属性攻撃力 の両方から合流する
CRIMSON_ENDURANCE_2_1 = _endurance(
    "crimson_endurance_2_1", (CRIMSON_ENDING_FLAME,),
)

CRIMSON_RAGING_FLAME_EDGE_1 = _node(
    "crimson_raging_flame_edge_1", "怒炎狂鋭・一", RagingFlameEdge1(),
    (CRIMSON_ENDURANCE_3_2,),
)
CRIMSON_FIRE_ATK_RAGING_FLAME_EDGE_2 = _fire_atk(
    "crimson_fire_atk_raging_flame_edge_2",
    (CRIMSON_RAGING_FLAME_EDGE_1, CRIMSON_ENDURANCE_2_1),
)

CRIMSON_FLAME_SECRET_ART = _node(
    "crimson_flame_secret_art", "火焔奥義", FlameSecretArt(),
    (CRIMSON_ENDURANCE_3_1, CRIMSON_STRENGTH_3_1),
)
CRIMSON_ENDURANCE_SOUL_FLAME = _endurance(
    "crimson_endurance_soul_flame", (CRIMSON_FLAME_SECRET_ART,),
)
CRIMSON_SOUL_FLAME = _node(
    "crimson_soul_flame", "魂焔", SoulFlame(), (CRIMSON_ENDURANCE_SOUL_FLAME,),
)
CRIMSON_STRENGTH_RAGING_FLAME_EDGE_2 = _strength(
    "crimson_strength_raging_flame_edge_2",
    (CRIMSON_ENDURANCE_2_1, CRIMSON_SOUL_FLAME),
)

CRIMSON_RAGING_FLAME_EDGE_2 = _node(
    "crimson_raging_flame_edge_2", "怒炎狂鋭・二", RagingFlameEdge2(),
    (CRIMSON_STRENGTH_RAGING_FLAME_EDGE_2, CRIMSON_FIRE_ATK_RAGING_FLAME_EDGE_2),
)
CRIMSON_ENDURANCE_1_2 = _endurance(
    "crimson_endurance_1_2", (CRIMSON_RAGING_FLAME_EDGE_2,),
)


# ── 耐久力1-3 の系統 ────────────────────────────────────────────────
CRIMSON_STRENGTH_FLAME_AREA_SPIRIT_FIRE = _strength(
    "crimson_strength_flame_area_spirit_fire", (CRIMSON_FLAME_AREA_SPIRIT_FIRE,),
)
CRIMSON_FIRE_ATK_FLAME_FOCUS = _fire_atk(
    "crimson_fire_atk_flame_focus", (CRIMSON_FALLING_FLAME_DANCE_SECOND,),
)
CRIMSON_FLAME_FOCUS = _node(
    "crimson_flame_focus", "炎舞［集中］", FlameFocus(),
    (CRIMSON_FIRE_ATK_FLAME_FOCUS, CRIMSON_STRENGTH_FLAME_AREA_SPIRIT_FIRE),
)
CRIMSON_ENDURANCE_FLAME_FOCUS = _endurance(
    "crimson_endurance_flame_focus", (CRIMSON_FLAME_FOCUS,),
)

CRIMSON_FLAME_AREA_HASTE = _node(
    "crimson_flame_area_haste", "炎舞エリア・迅速", FlameAreaHaste(),
    (CRIMSON_STRENGTH_3_2, CRIMSON_FALLING_FLAME_DANCE_SECOND),
)
CRIMSON_ENDURANCE_IMPACT_COMBO = _endurance(
    "crimson_endurance_impact_combo", (CRIMSON_FLAME_AREA_HASTE,),
)
CRIMSON_IMPACT_COMBO = _node(
    "crimson_impact_combo", "クリムゾンインパクト［連撃］", CrimsonImpactCombo(),
    (CRIMSON_ENDURANCE_IMPACT_COMBO,),
)

CRIMSON_FIRE_ATK_FALLING_FLAME_DANCE_FIRST = _fire_atk(
    "crimson_fire_atk_falling_flame_dance_first",
    (CRIMSON_IMPACT_COMBO, CRIMSON_ENDURANCE_FLAME_FOCUS),
)
CRIMSON_FALLING_FLAME_DANCE_FIRST = _node(
    "crimson_falling_flame_dance_first", "墜炎ノ舞・初式", FallingFlameDanceFirst(),
    (CRIMSON_FIRE_ATK_FALLING_FLAME_DANCE_FIRST,),
)
CRIMSON_ENDURANCE_1_3 = _endurance(
    "crimson_endurance_1_3", (CRIMSON_FALLING_FLAME_DANCE_FIRST,),
)


TWIN_STRIKER_CRIMSON_ABILITY_TREE = AbilityPattern(
    id="TwinStrikerCrimsonAbilityTree",
    display_name="炎舞アビリティーツリー",
    roots=(
        CRIMSON_ENDURANCE_1_1,
        CRIMSON_ENDURANCE_1_2,
        CRIMSON_ENDURANCE_1_3,
    ),
    # 1ノード1ポイント。上限70に対して選べるノードは 31 + 58 = 89 あるので、
    # 上限も後半の解放条件も実際に効く。
    point_limit=70,
    second_half_unlock_points=50,
    # Job.passives に置いた共通アビリティ(30) + 炎舞型(1)。木の外だがポイントは使っている。
    fixed_first_half_points=31,
)
