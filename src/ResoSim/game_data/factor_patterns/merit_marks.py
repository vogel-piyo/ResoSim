"""祈願心相晶「累功の刻傷」（大陸版の名前は累功刻痕。長期戦で伸びる時間経過型）。

固有効果: 戦闘開始から10秒ごとに「刻傷」を1スタック。開始から360秒で全部消え、その戦闘中は二度と得られない。
1スタックにつき攻撃力+25（シーズンレベルで最大+40）。

分岐の選択肢と効果は下のノードの定義に書いてある。

E（超負荷／再始動。被ダメージ軽減・致死の軽減）は計算に効かないので載せていない。

**仮**:
- シーズンレベルは最大とし、1スタック+40（力溜めで+80）
- スタックに上限は無い（360秒で消えるまで増える）

戦闘開始は**最初のヒット**（ゲーム内で確認。`BattleState.first_hit_time`）。最初のヒットまでは
経過0秒として扱う（配置の3スタックだけ）。時刻0から数えると、戦闘時間も最初のヒットから数えるので、
最初のヒットの前に待つだけで刻傷が貯まり、最適化が開幕に何もしない待ちを並べていた。
- 漸進の力は、30スタックに届いた後は（消えるまで）ずっと1.2倍
- 終末精算の300秒は戦闘開始（最初のヒット）から数える
- D の倍率は攻撃力の分にだけ掛ける（A の効果には掛けない）
"""

from game_data.factor_patterns.psychoscope import add_adaptive_atk
from game_data.factor_patterns.oath import branch, has_node_modifier, node, oath_pattern
from game_data.imagines.imagine import add_adaptive_atk_up
from model.modifier import Modifier


PREFIX = "merit_marks"


def elapsed(battle_state):
    """戦闘開始（最初のヒット）からの経過秒。最初のヒットの前は0。"""
    first = battle_state.first_hit_time
    return 0.0 if first is None else battle_state.time - first


def mark_stacks(character, now):
    """戦闘開始（最初のヒット）から `now` 秒の刻傷の数（経過時間だけで決まる）。"""
    if now >= MeritMarksCore.LIFETIME:
        return 0
    interval = MeritMarksCore.INTERVAL
    if has_node_modifier(character, Accumulate):
        interval = Accumulate.INTERVAL
    elif has_node_modifier(character, Gust):
        interval = Gust.INTERVAL
    initial = Deploy.INITIAL if has_node_modifier(character, Deploy) else 0
    return initial + int(now // interval)


class MeritMarksCore(Modifier):
    INTERVAL = 10.0
    LIFETIME = 360.0
    ATK_PER_STACK = 40
    THRESHOLD = 20

    def modify_raw(self, context):
        character = context.character
        now = elapsed(context.battle_state)
        stacks = mark_stacks(character, now)
        if not stacks:
            return
        per_stack = Accumulate.ATK_PER_STACK if has_node_modifier(character, Accumulate) \
            else self.ATK_PER_STACK
        scale = 1.0
        if has_node_modifier(character, GoldenHour) and (
                GoldenHour.LOW <= stacks <= GoldenHour.HIGH):
            scale *= GoldenHour.MULTIPLIER
        # 刻傷は消えるまで増える一方なので、届いたかどうかは今の数で分かる
        if has_node_modifier(character, Sequence) and stacks >= Sequence.STACKS:
            scale *= Sequence.MULTIPLIER
        stat = context.working_stat
        add_adaptive_atk(stat, character.job, per_stack * stacks * scale)
        excess = max(0, stacks - self.THRESHOLD)
        if excess:
            if has_node_modifier(character, CriticalChant):
                stat.chant_speed_bonus += CriticalChant.PER_STACK * excess
            if has_node_modifier(character, CriticalSpeed):
                stat.attack_speed_bonus += CriticalSpeed.PER_STACK * excess
            if has_node_modifier(character, CriticalAttribute):
                add_adaptive_atk_up(context, CriticalAttribute.PER_STACK * excess)

    def modify_final(self, context):
        character = context.character
        now = elapsed(context.battle_state)
        if (has_node_modifier(character, Reckoning)
                and Reckoning.AFTER <= now < self.LIFETIME):
            context.final_stat.dmg_genmou += Reckoning.DMG_GENMOU


class CriticalChant(Modifier):
    """限界詠唱: 刻傷20を超えた1スタックごとに詠唱速度+1.6%。"""

    PER_STACK = 0.016


class CriticalSpeed(Modifier):
    """限界攻速: 刻傷20を超えた1スタックごとに攻撃速度+0.8%。"""

    PER_STACK = 0.008


class CriticalAttribute(Modifier):
    """限界属性: 刻傷20を超えた1スタックごとに攻撃力+0.8%。"""

    PER_STACK = 0.008


class Deploy(Modifier):
    """配置: 戦闘開始時に3スタック。"""

    INITIAL = 3


class Accumulate(Modifier):
    """力溜め: 獲得間隔15秒、1スタックの攻撃力+80。"""

    INTERVAL = 15.0
    ATK_PER_STACK = 80


class Gust(Modifier):
    """疾風: 獲得間隔8秒。"""

    INTERVAL = 8.0


class GoldenHour(Modifier):
    """黄金の時: 20〜24スタックのとき効果1.2倍。"""

    LOW = 20
    HIGH = 24
    MULTIPLIER = 1.2


class Sequence(Modifier):
    """漸進の力: 30スタックに届いたら効果1.2倍。"""

    STACKS = 30
    MULTIPLIER = 1.2


class Reckoning(Modifier):
    """終末精算: 刻傷を得始めて300秒経つと祈願ダメージ+30%。"""

    AFTER = 300.0
    DMG_GENMOU = 0.30


MERIT_MARKS = oath_pattern(
    id=PREFIX,
    display_name="累功の刻傷",
    core=node(f"{PREFIX}_core", "刻傷", MeritMarksCore()),
    branches=(
        branch(PREFIX, "a",
               node(f"{PREFIX}_critical_chant", "限界詠唱", CriticalChant()),
               node(f"{PREFIX}_critical_speed", "限界攻速", CriticalSpeed()),
               node(f"{PREFIX}_critical_attribute", "限界属性", CriticalAttribute())),
        branch(PREFIX, "b",
               node(f"{PREFIX}_deploy", "配置", Deploy()),
               node(f"{PREFIX}_accumulate", "力溜め", Accumulate()),
               node(f"{PREFIX}_gust", "疾風", Gust())),
        branch(PREFIX, "d",
               node(f"{PREFIX}_golden_hour", "黄金の時", GoldenHour()),
               node(f"{PREFIX}_sequence", "漸進の力", Sequence())),
    ),
    capstone=node(f"{PREFIX}_final", "終末精算", Reckoning()),
)
