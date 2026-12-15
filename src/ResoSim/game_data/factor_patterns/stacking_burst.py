"""祈願心相晶「累勢ブラスト」（大陸版の名前は叠势迸破、力溜め＝蓄势・ブラスト＝迸破。通常・特殊攻撃主体）。

固有効果: 通常攻撃・特殊攻撃で15回ダメージを与えるごとに「力溜め」を1スタック（8秒、最大5）。最大スタックで
「ブラスト」（8秒）に変わり、ブラストの間は力溜めを溜められない。力溜めは1スタックにつき攻撃力+74（シーズンレベルで最大+112）、
ブラストは攻撃力+400（最大+700）。

分岐の選択肢と効果は下のノードの定義に書いてある。

**仮**:
- シーズンレベルは最大とし、力溜め+112・ブラスト+700（深層累積で+840）
- 力溜めの8秒はスタックを得るたびに全部が更新される
- 接敵の「近接ダメージのカウント+7」は、近接の攻撃（`Skill.is_melee`）の1ヒットを1＋7＝8回と数えるものとした
  （双炎型の3分間の実測で、通常攻撃・特殊攻撃の約2ヒットで力溜めが1つ付き、力溜め7つ＝ブラストが13ヒットごとだった。
  この数え方では14ヒットになり、1ヒット遅い）。静止は常に成り立つので、ブラストは最大の5秒延びる（13秒。実測も13秒）
- 激動・二重の倍率は攻撃力の加算分に掛ける（A の効果には掛けない）
"""

from game_data.battle_helpers import state_of
from game_data.factor_patterns.psychoscope import add_adaptive_atk
from game_data.factor_patterns.oath import branch, has_node_modifier, node, oath_pattern
from game_data.imagines.imagine import add_adaptive_atk_up
from model.modifier import Modifier


PREFIX = "stacking_burst"
COUNTED_SKILL_TYPES = ("basic", "special")


class _BurstState:
    def __init__(self):
        self.hits = 0.0
        self.stacks = 0
        self.stacks_until = 0.0
        self.burst_until = None

    def settle(self, now, character):
        """時間で終わったものを片付ける（ブラストの終わりの余韻も）。"""
        if self.burst_until is not None and now + 1e-9 >= self.burst_until:
            end = self.burst_until
            self.burst_until = None
            if has_node_modifier(character, Afterglow):
                self.stacks = Afterglow.STACKS
                self.stacks_until = end + StackingBurstCore.STACK_DURATION
        if self.stacks and now + 1e-9 >= self.stacks_until:
            self.stacks = 0

    def bursting(self, now):
        return self.burst_until is not None and now < self.burst_until


def _state(battle_state, character):
    state = state_of(battle_state, "_stacking_burst_state", _BurstState)
    state.settle(battle_state.time, character)
    return state


def _scales(character):
    stack_scale = burst_scale = 1.0
    if has_node_modifier(character, Surge):
        burst_scale *= Surge.MULTIPLIER
    if has_node_modifier(character, Double):
        stack_scale *= Double.MULTIPLIER
        burst_scale *= Double.MULTIPLIER
    return stack_scale, burst_scale


class StackingBurstCore(Modifier):
    HITS_PER_STACK = 15
    MAX_STACKS = 5
    STACK_DURATION = 8.0
    BURST_DURATION = 8.0
    STACK_ATK = 112
    BURST_ATK = 700

    def on_hit(self, context, result, simulator):
        if context.skill.skill_type not in COUNTED_SKILL_TYPES:
            return
        character = simulator.character
        now = simulator.state.time
        state = _state(simulator.state, character)
        if state.bursting(now):
            return
        required = self.HITS_PER_STACK - (
            QuickDrive.REDUCTION if has_node_modifier(character, QuickDrive) else 0
        )
        count = 1
        if context.skill.is_melee and has_node_modifier(character, Engage):
            count += Engage.MELEE_COUNT
        state.hits += context.skill.damage_weight * count
        if state.hits < required:
            return
        state.hits -= required
        state.stacks += 1
        state.stacks_until = now + self.STACK_DURATION
        maximum = self.MAX_STACKS + (
            DeepStore.EXTRA if has_node_modifier(character, DeepStore) else 0
        )
        if state.stacks >= maximum:
            state.stacks = 0
            duration = self.BURST_DURATION + (
                Engage.EXTENSION if has_node_modifier(character, Engage) else 0.0
            )
            state.burst_until = now + duration

    def modify_raw(self, context):
        character = context.character
        now = context.battle_state.time
        state = _state(context.battle_state, character)
        stack_scale, burst_scale = _scales(character)
        stat = context.working_stat
        if state.stacks:
            add_adaptive_atk(stat, character.job, self.STACK_ATK * state.stacks * stack_scale)
            if has_node_modifier(character, Chant):
                stat.attack_speed_bonus += Chant.PER_STACK * state.stacks
        if state.bursting(now):
            atk = DeepStore.BURST_ATK if has_node_modifier(character, DeepStore) else self.BURST_ATK
            add_adaptive_atk(stat, character.job, atk * burst_scale)
            if has_node_modifier(character, Haste):
                stat.chant_speed_bonus += Haste.CHANT_SPEED
            if has_node_modifier(character, Chant):
                stat.attack_speed_bonus += Chant.BURST
            if has_node_modifier(character, Break):
                add_adaptive_atk_up(context, Break.ATK_UP)

    def modify_final(self, context):
        character = context.character
        if not has_node_modifier(character, Finale):
            return
        state = _state(context.battle_state, character)
        bonus = Finale.PER_STACK * state.stacks
        if state.bursting(context.battle_state.time):
            bonus += Finale.BURST
        context.final_stat.dmg_genmou += bonus


class Haste(Modifier):
    """疾: ブラスト中 詠唱速度+15%。"""

    CHANT_SPEED = 0.15


class Chant(Modifier):
    """詠: 力溜め1つにつき攻撃速度+0.8%、ブラスト中+5%。"""

    PER_STACK = 0.008
    BURST = 0.05


class Break(Modifier):
    """破: ブラスト中 攻撃力+8%。"""

    ATK_UP = 0.08


class QuickDrive(Modifier):
    """疾駆: 力溜めに要る回数-7。"""

    REDUCTION = 7


class Engage(Modifier):
    """接敵: 近接ダメージのカウント+7、静止中1秒ごとにブラストを0.5秒延長（最大5秒）。

    近接の攻撃の1ヒットを1＋7回と数える（仮）。常に静止しているので5秒延びる。
    """

    MELEE_COUNT = 7
    EXTENSION = 5.0


class Surge(Modifier):
    """激動: ブラストの効果1.5倍。"""

    MULTIPLIER = 1.5


class Double(Modifier):
    """二重: 力溜めとブラストの効果1.35倍。"""

    MULTIPLIER = 1.35


class DeepStore(Modifier):
    """深層累積: 力溜めの上限+2（ブラストに要る数も+2）、ブラストの攻撃力が840に。"""

    EXTRA = 2
    BURST_ATK = 840


class Afterglow(Modifier):
    """余韻: ブラストの終わりに力溜め+2。"""

    STACKS = 2


class Finale(Modifier):
    """終: 力溜め1つにつき祈願ダメージ+1.6%、ブラスト中+10%。"""

    PER_STACK = 0.016
    BURST = 0.10


STACKING_BURST = oath_pattern(
    id=PREFIX,
    display_name="累勢ブラスト",
    core=node(f"{PREFIX}_core", "累勢ブラスト", StackingBurstCore()),
    branches=(
        branch(PREFIX, "a",
               node(f"{PREFIX}_haste", "疾", Haste()),
               node(f"{PREFIX}_chant", "詠", Chant()),
               node(f"{PREFIX}_break", "破", Break())),
        branch(PREFIX, "b",
               node(f"{PREFIX}_quick_drive", "疾駆", QuickDrive()),
               node(f"{PREFIX}_engage", "接敵", Engage())),
        branch(PREFIX, "d",
               node(f"{PREFIX}_surge", "激動", Surge()),
               node(f"{PREFIX}_double", "二重", Double())),
        branch(PREFIX, "e",
               node(f"{PREFIX}_deep_store", "深層累積", DeepStore()),
               node(f"{PREFIX}_afterglow", "余韻", Afterglow())),
    ),
    capstone=node(f"{PREFIX}_final", "終", Finale()),
)
