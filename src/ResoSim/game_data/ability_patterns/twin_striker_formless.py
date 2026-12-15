"""双炎（Twin Striker Formless）アビリティツリー。

形はゲーム内の表示から写した構造。ゲーム内の最上部にある「双炎型」と、その上の
共通アビリティツリー前半は Job.passives にある（炎舞の木と同じ扱い。ポイント 共通30 + 双炎型1 = 31 は
`fixed_first_half_points`）。したがって roots は双炎型の直下の2本の耐久力ノード。

- 前半30ノード・後半29ノード（炎舞と同じ数）。前半の終わりの「双炎・幸運」「フレアバースト[烈焔]」
  「火属性攻撃力6」が後半の入口を children に持つ
- ポイントの上限70・後半の解放50・数値ノードの値（耐久力+30／筋力+10／火属性攻撃力+5）は炎舞と同じ
  （ゲーム内で確認。数値ノードは `twin_striker_crimson_stat_nodes.py` のファクトリを使う）
- 構造の中で番号の付いた数値ノード（耐久力2・筋力3・火属性攻撃力4 …）と「…」の付いたノードは**合流**
  （同じノードを複数の親が持つ）。同じインスタンスを共有して表すので、定義は葉から根へ向かって並べる

S4 の木は S3 と同じ形とした（S4 で効果が変わったのは無上の戦域・幸運の連刃の2つ。木の形が変わったかは未確認。仮）。
"""

from game_data.abilities.twin_striker_formless import (
    BurnAcceleration,
    CrimsonBlowDerive,
    DoubleInferno,
    EndingFlame,
    EruptionBreak,
    EruptionBreakLuck,
    EruptionCombo,
    EruptionFlame,
    EruptionLuck,
    EruptionLucky,
    EruptionMastery,
    FlameAssault,
    FlameAxePact,
    FlameWheelReturn,
    FlareBurstInferno,
    FlareBurstLuck,
    FormlessBurnAttack,
    FormlessCombo,
    FormlessLuckySoul,
    FormlessMultiFlameSlash,
    FormlessSpiritFireHarvest,
    FormlessStrengthSoul,
    HellfireMeteor,
    Inferno,
    JakumetsuHellfire,
    LuckyBlade,
    SpiritFireReturn,
    Starfire,
    SupremeBattlefield,
)
from .ability_node import AbilityNode, FIRST_HALF, SECOND_HALF
from .ability_pattern import AbilityPattern
from .twin_striker_crimson_stat_nodes import (
    endurance_node,
    fire_atk_node,
    strength_node,
)


def _node(node_id, display_name, ability, children=(), section=FIRST_HALF):
    return AbilityNode(
        id=node_id, display_name=display_name, ability=ability,
        children=children, section=section,
    )


def _later(node_id, display_name, ability, children=()):
    return _node(node_id, display_name, ability, children, SECOND_HALF)


def _end(node_id, children=()):
    return endurance_node(f"formless_{node_id}", children, SECOND_HALF)


def _str(node_id, children=()):
    return strength_node(f"formless_{node_id}", children, SECOND_HALF)


def _fire(node_id, children=()):
    return fire_atk_node(f"formless_{node_id}", children, SECOND_HALF)


# ===========================================================================
# 後半
# ===========================================================================

# ── 双炎・幸運 から ──────────────────────────────────────────────
JAKUMETSU_HELLFIRE = _later("jakumetsu_hellfire", "寂滅の業火", JakumetsuHellfire())
FIRE_JAKUMETSU = _fire("fire_atk_jakumetsu", (JAKUMETSU_HELLFIRE,))

BURN_ATTACK = _later("burn_attack", "焚攻", FormlessBurnAttack())
BURN_ACCELERATION = _later("burn_acceleration", "燃焼加速", BurnAcceleration())
STRENGTH_SUPREME = _str("strength_supreme", (BURN_ATTACK, BURN_ACCELERATION))
SUPREME_BATTLEFIELD = _later(
    "supreme_battlefield", "無上の戦域", SupremeBattlefield(), (STRENGTH_SUPREME,),
)
LUCKY_BLADE = _later("lucky_blade", "幸運の連刀", LuckyBlade(), (BURN_ACCELERATION,))
ENDURANCE_10 = _end("endurance_10", (LUCKY_BLADE,))
STRENGTH_BURN_ATTACK = _str("strength_burn_attack", (BURN_ATTACK,))
ENDURANCE_STRENGTH_SOUL = _end(
    "endurance_strength_soul", (STRENGTH_BURN_ATTACK, SUPREME_BATTLEFIELD, ENDURANCE_10),
)
FORMLESS_STRENGTH_SOUL = _later(
    "formless_strength_soul", "双炎・筋力", FormlessStrengthSoul(), (ENDURANCE_STRENGTH_SOUL,),
)

HELLFIRE_METEOR = _later("hellfire_meteor", "流星火", HellfireMeteor())
ENDURANCE_ENDING_FLAME = _end("endurance_ending_flame", (ENDURANCE_10, HELLFIRE_METEOR))
ENDING_FLAME = _later("ending_flame", "終焉の焔", EndingFlame(), (ENDURANCE_ENDING_FLAME,))
STRENGTH_ENDING_FLAME = _str("strength_ending_flame", (ENDING_FLAME,))

ENDURANCE_LUCKY_SOUL = _end(
    "endurance_lucky_soul", (FIRE_JAKUMETSU, FORMLESS_STRENGTH_SOUL, STRENGTH_ENDING_FLAME),
)

# ── フレアバースト[烈焔] から ────────────────────────────────────
ERUPTION_MASTERY = _later("eruption_mastery", "イラプション[極意]", EruptionMastery())
STRENGTH_11 = _str("strength_11", (ERUPTION_MASTERY,))
ERUPTION_FLAME = _later("eruption_flame", "イラプション・焔", EruptionFlame(), (STRENGTH_11,))
ENDURANCE_9 = _end("endurance_9", (ERUPTION_FLAME,))
FLARE_BURST_LUCK = _later("flare_burst_luck", "フレアバースト[幸運]", FlareBurstLuck())
STRENGTH_FLARE_BURST = _str("strength_flare_burst", (FLARE_BURST_LUCK, ENDURANCE_9))

# ── 火属性攻撃力6 から ───────────────────────────────────────────
STARFIRE = _later("starfire", "星火", Starfire())
FIRE_STARFIRE = _fire("fire_atk_starfire", (STARFIRE,))
ERUPTION_LUCKY = _later(
    "eruption_lucky", "イラプション・幸", EruptionLucky(), (STRENGTH_11, FIRE_STARFIRE),
)
ENDURANCE_ERUPTION_LUCKY = _end("endurance_eruption_lucky", (ERUPTION_LUCKY,))
ERUPTION_COMBO = _later(
    "eruption_combo", "イラプション[連撃]", EruptionCombo(),
    (ENDURANCE_9, ENDURANCE_ERUPTION_LUCKY),
)
FORMLESS_COMBO = _later("formless_combo", "双炎[連撃]", FormlessCombo())
STRENGTH_FORMLESS_COMBO = _str("strength_formless_combo", (FORMLESS_COMBO,))


# ===========================================================================
# 前半
# ===========================================================================

def _e(node_id, children=()):
    return endurance_node(f"formless_{node_id}", children)


def _s(node_id, children=()):
    return strength_node(f"formless_{node_id}", children)


def _f(node_id, children=()):
    return fire_atk_node(f"formless_{node_id}", children)


# 前半の終わり（後半の入口を children に持つ）
FORMLESS_LUCKY_SOUL = _node(
    "formless_lucky_soul", "双炎・幸運", FormlessLuckySoul(), (ENDURANCE_LUCKY_SOUL,),
)
FLARE_BURST_INFERNO = _node(
    "flare_burst_inferno", "フレアバースト[烈焔]", FlareBurstInferno(), (STRENGTH_FLARE_BURST,),
)
FIRE_ATK_6 = _f("fire_atk_6", (STRENGTH_FORMLESS_COMBO, ERUPTION_COMBO))

# ── 炎斧の契約 の系統 ────────────────────────────────────────────
MULTI_FLAME_SLASH = _node("multi_flame_slash", "多重炎斬", FormlessMultiFlameSlash())
STRENGTH_MULTI_FLAME_SLASH = _s("strength_multi_flame_slash", (MULTI_FLAME_SLASH,))
SPIRIT_FIRE_RETURN = _node(
    "spirit_fire_return", "霊火回帰", SpiritFireReturn(), (STRENGTH_MULTI_FLAME_SLASH,),
)
ENDURANCE_SPIRIT_FIRE_RETURN = _e("endurance_spirit_fire_return", (SPIRIT_FIRE_RETURN,))
FLAME_WHEEL_RETURN = _node(
    "flame_wheel_return", "炎輪回帰", FlameWheelReturn(), (ENDURANCE_SPIRIT_FIRE_RETURN,),
)
STRENGTH_FLAME_WHEEL_RETURN = _s("strength_flame_wheel_return", (FLAME_WHEEL_RETURN,))

FIRE_ATK_4 = _f("fire_atk_4", (FORMLESS_LUCKY_SOUL,))
FLAME_ASSAULT = _node("flame_assault", "火焔突撃", FlameAssault(), (FIRE_ATK_4,))
ENDURANCE_5 = _e("endurance_5", (FLARE_BURST_INFERNO,))
DOUBLE_INFERNO = _node("double_inferno", "二重烈焔", DoubleInferno(), (ENDURANCE_5,))
STRENGTH_3 = _s("strength_3", (FIRE_ATK_4, DOUBLE_INFERNO))
ENDURANCE_2 = _e("endurance_2", (FLAME_ASSAULT, STRENGTH_3))

FLAME_AXE_PACT = _node(
    "flame_axe_pact", "炎斧の契約", FlameAxePact(),
    (STRENGTH_FLAME_WHEEL_RETURN, ENDURANCE_2),
)
ENDURANCE_FLAME_AXE_PACT = _e("endurance_flame_axe_pact", (FLAME_AXE_PACT,))

# ── イラプション[破攻] の系統 ─────────────────────────────────────
ENDURANCE_6 = _e("endurance_6", (FLARE_BURST_INFERNO,))
ERUPTION_BREAK_LUCK = _node(
    "eruption_break_luck", "イラプション・破", EruptionBreakLuck(), (ENDURANCE_6, FIRE_ATK_6),
)
INFERNO = _node("inferno", "烈焔", Inferno(), (ENDURANCE_6,))
ENDURANCE_CRIMSON_BLOW_2 = _e("endurance_crimson_blow_2", (INFERNO, ERUPTION_BREAK_LUCK))
CRIMSON_BLOW = _node(
    "crimson_blow", "クリムゾンブロウ", CrimsonBlowDerive(), (ENDURANCE_CRIMSON_BLOW_2,),
)
ENDURANCE_CRIMSON_BLOW = _e("endurance_crimson_blow", (STRENGTH_3, CRIMSON_BLOW))

SPIRIT_FIRE_HARVEST = _node("spirit_fire_harvest", "霊火刈奪", FormlessSpiritFireHarvest())
STRENGTH_SPIRIT_FIRE_HARVEST = _s("strength_spirit_fire_harvest", (SPIRIT_FIRE_HARVEST,))
FIRE_ERUPTION_BREAK_LUCK = _f("fire_atk_eruption_break_luck", (ERUPTION_BREAK_LUCK,))
ERUPTION_LUCK = _node(
    "eruption_luck", "イラプション[幸運]", EruptionLuck(),
    (STRENGTH_SPIRIT_FIRE_HARVEST, FIRE_ERUPTION_BREAK_LUCK),
)
FIRE_ERUPTION_LUCK = _f("fire_atk_eruption_luck", (ERUPTION_LUCK,))
ERUPTION_BREAK = _node(
    "eruption_break", "イラプション[破攻]", EruptionBreak(),
    (ENDURANCE_CRIMSON_BLOW, FIRE_ERUPTION_LUCK),
)
ENDURANCE_ERUPTION_BREAK = _e("endurance_eruption_break", (ERUPTION_BREAK,))


TWIN_STRIKER_FORMLESS_ABILITY_TREE = AbilityPattern(
    id="TwinStrikerFormlessAbilityTree",
    display_name="双炎アビリティーツリー",
    roots=(ENDURANCE_FLAME_AXE_PACT, ENDURANCE_ERUPTION_BREAK),
    # 炎舞と同じ: 1ノード1ポイント・上限70・前半50ポイントで後半が開く
    point_limit=70,
    second_half_unlock_points=50,
    # Job.passives に置いた共通アビリティ(30) + 双炎型(1)
    fixed_first_half_points=31,
)
