"""祈願心相晶「イマジン具現」（大陸版の名前は幻想具现。共鳴スキル特化）。

固有効果: 共鳴スキル（イマジン）のアクティブ効果の属性ダメージ+20%。代わりに共鳴スキル以外の最終ダメージ-50%。

分岐の選択肢と効果は下のノードの定義に書いてある。

「共鳴スキルのダメージ」はイマジンの攻撃（`skill_type == "imagine"`）と、イマジンの効果が撃つ追加の攻撃
（`ImagineProc`）。「属性ダメージ」は属性ボーナス（`FinalStat.skill_element_bonus`）へ足す。

**仮**:
- 「コピー系の追加ダメージはさらに減衰」は入れていない
- 連鎖・周期・思念爆発の効果は共鳴スキルのダメージにだけ掛かる
- 周期は戦闘開始から30秒ごとの前半15秒
"""

from game_data.battle_helpers import counter, state_of
from game_data.factor_patterns.oath import branch, has_node_modifier, node, oath_pattern
from game_data.imagines.imagine import ImagineProc, is_class_skill
from model.modifier import Modifier


PREFIX = "imagine_manifest"
_MARKS = "_imagine_manifest_marks"


def is_imagine_damage(skill):
    return skill.skill_type == "imagine" or isinstance(skill, ImagineProc)


class _ChainStacks:
    """連鎖のスタック（タイマーは全体で1つ。命中のたびに戻る）。"""

    def __init__(self):
        self.count = 0
        self.until = 0.0

    def active(self, now):
        return self.count if self.until > now + 1e-9 else 0


class ImagineManifestCore(Modifier):
    ELEMENT_BONUS = 0.20
    NON_IMAGINE_MULTIPLIER = 0.5

    def modify_final(self, context):
        skill = context.skill
        if skill.name is None:      # 戦闘開始時の最大HPなど（NO_SKILL）
            return
        stat = context.final_stat
        if not is_imagine_damage(skill):
            stat.damage_multiplier *= self.NON_IMAGINE_MULTIPLIER
            return
        character = context.character
        now = context.battle_state.time
        stat.skill_element_bonus += self.ELEMENT_BONUS
        if has_node_modifier(character, Ordinary):
            stat.dmg_genmou += Ordinary.DMG_GENMOU
        if has_node_modifier(character, ChainLink):
            stacks = state_of(context.battle_state, "_imagine_manifest_chain", _ChainStacks)
            stat.dmg_genmou += ChainLink.PER_STACK * stacks.active(now)
        if has_node_modifier(character, Cycle):
            if now % Cycle.PERIOD < Cycle.DURATION:
                stat.skill_element_bonus += Cycle.ELEMENT_BONUS
        if has_node_modifier(character, Harmony) and character.consumables:
            stat.skill_element_bonus += Harmony.ELEMENT_BONUS
        if has_node_modifier(character, Refine):
            stat.refinement_up += Refine.RATE
        if has_node_modifier(character, Overflow):
            excess = max(0.0, stat.season_strength - Overflow.THRESHOLD)
            stat.skill_element_bonus += Overflow.PER_POINT * (excess // Overflow.STEP)

    def on_hit(self, context, result, simulator):
        if not has_node_modifier(simulator.character, ChainLink):
            return
        if not is_imagine_damage(context.skill):
            return
        stacks = state_of(simulator.state, "_imagine_manifest_chain", _ChainStacks)
        now = simulator.state.time
        stacks.count = min(ChainLink.MAX_STACKS, stacks.active(now) + 1)
        stacks.until = now + ChainLink.DURATION

    def on_cast(self, skill, simulator):
        if not has_node_modifier(simulator.character, Burst):
            return
        marks = counter(simulator.state, _MARKS)
        active = [a for a in simulator.state.active_modifiers if isinstance(a.modifier, BurstBuff)]
        if is_class_skill(skill) and skill.can_be_lucky:
            if not active:      # 効果中は印がたまらない
                marks.value = min(Burst.MAX_MARKS, marks.value + 1)
        elif skill.skill_type == "imagine":
            for buff in active:     # 効果中にもう一度使うと消える
                simulator.buff_manager.remove(buff)
            if marks.value:
                simulator.buff_manager.refresh(BurstBuff(marks.value), Burst.DURATION)
                marks.value = 0


class BurstBuff(Modifier):
    affects_recast_speed = False

    def __init__(self, marks):
        self.marks = marks

    def modify_active_final(self, context):
        if is_imagine_damage(context.skill):
            context.final_stat.dmg_genmou += Burst.PER_MARK * self.marks


class Ordinary(Modifier):
    """通常幻化: 非変身中、共鳴スキルの祈願ダメージ+200%。"""

    DMG_GENMOU = 2.0


class Transformed(Modifier):
    """変身実体化: 変身中、共鳴スキルの祈願ダメージ+5%（変身するイマジンが無いので効かない）。"""


class ChainLink(Modifier):
    """連鎖: 共鳴スキルの命中ごとに2秒間、祈願ダメージ+0.5%（10スタック）。"""

    PER_STACK = 0.005
    DURATION = 2.0
    MAX_STACKS = 10


class Cycle(Modifier):
    """周期: 30秒ごとに15秒間、属性ダメージ+10%。"""

    PERIOD = 30.0
    DURATION = 15.0
    ELEMENT_BONUS = 0.10


class PhantomBody(Modifier):
    """幻身強化: 変身中（効かない）。"""


class Burst(Modifier):
    """思念爆発: クラススキルで印（最大10）、共鳴スキルの使用で全部使って1つにつき祈願ダメージ+20%（5秒）。

    効果中は印がたまらず、もう一度共鳴スキルを使うと消える。
    """

    MAX_MARKS = 10
    PER_MARK = 0.20
    DURATION = 5.0


class Harmony(Modifier):
    """共鳴調和: 料理・薬を使っていれば共鳴スキルの属性ダメージ+3%。"""

    ELEMENT_BONUS = 0.03


class Refine(Modifier):
    """共鳴精錬: 共鳴スキルの精錬攻撃力+10%。"""

    RATE = 0.10


class Overflow(Modifier):
    """具現超過: 祈り強度3000を超えた分10ごとに共鳴スキルの属性ダメージ+0.1%。"""

    THRESHOLD = 3000
    STEP = 10
    PER_POINT = 0.001


IMAGINE_MANIFEST = oath_pattern(
    id=PREFIX,
    display_name="イマジン具現",
    core=node(f"{PREFIX}_core", "イマジン具現", ImagineManifestCore()),
    branches=(
        branch(PREFIX, "a",
               node(f"{PREFIX}_ordinary", "通常幻化", Ordinary()),
               node(f"{PREFIX}_transformed", "変身実体化", Transformed())),
        branch(PREFIX, "b",
               node(f"{PREFIX}_chain", "連鎖", ChainLink()),
               node(f"{PREFIX}_cycle", "周期", Cycle())),
        branch(PREFIX, "d",
               node(f"{PREFIX}_phantom_body", "幻身強化", PhantomBody()),
               node(f"{PREFIX}_burst", "思念爆発", Burst())),
        branch(PREFIX, "e",
               node(f"{PREFIX}_harmony", "共鳴調和", Harmony()),
               node(f"{PREFIX}_refine", "共鳴精錬", Refine())),
    ),
    capstone=node(f"{PREFIX}_final", "具現超過", Overflow()),
)
