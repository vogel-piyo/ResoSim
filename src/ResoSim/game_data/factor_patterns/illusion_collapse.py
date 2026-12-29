"""祈願心相晶「幻滅の崩界」（大陸版の名前は幻灭崩界、固有効果は幻灭冲击）。

固有効果: 敵にダメージを与えると「幻滅の衝撃」が発動する（リキャスト5秒）。幻滅の衝撃は祈り強度×4000%の
固定ダメージで、ダメージアップ・属性ボーナス・万能・増強・シーズンダメージを受けず、「暴」以外は会心しない。

分岐の選択肢と効果は下のノードの定義に書いてある。

A（精・急）・B・E・終の倍率はそれぞれ別枠で掛け算（`FinalStat.damage_multiplier`）。

**仮**:
- 「敵にダメージを与えると」は自分のどの攻撃でもよい（幻滅の衝撃自身は除く）
- 分岐A の率（器用さ・ファスト・幸運・会心）は、バフの分まで入れた後の値で見る
- 連発の追加発動は同じ時刻に1発。期待値モードでは発動率の平均（約39.8%）で積む
- 弱体化は最初の発動から戦闘の終わりまで続く（重複不可）
- 対象が無いときは、E のどちらの条件も成立しているものとする（対象のHPを見る効果の約束）
"""

from game_data.battle_helpers import cooldown, counter, progress, state_of, target_state
from game_data.factor_patterns.oath import (
    OathStrike, branch, has_node_modifier, node, oath_pattern,
)
from game_data.skills.skill import Attack
from model.modifier import Modifier


PREFIX = "illusion_collapse"


class IllusionImpact(OathStrike):
    """幻滅の衝撃。倍率と会心は発動のたびに分岐から決める（`IllusionCollapseCore`）。"""

    name = "illusion_impact"
    scaling = "season_strength"
    can_crit = False
    RATIO = 40.0

    def __init__(self, violent=False):
        self.attacks = (Attack(ratio=self.RATIO, fixed=0),)
        self.always_crit = violent

    def modify_settled(self, context):
        stat = context.final_stat
        character = context.character
        multiplier = 1.0
        if has_node_modifier(character, Precise):
            multiplier *= 1 + min(Precise.PER_RATE * stat.mastery, Precise.CAP)
        if has_node_modifier(character, Swift):
            multiplier *= 1 + min(Swift.PER_RATE * stat.fast, Swift.CAP)
        if has_node_modifier(character, Fortunate):
            extra = min(Fortunate.RATIO_PER_RATE * stat.luck, Fortunate.CAP)
            multiplier *= (self.RATIO + extra) / self.RATIO
        if has_node_modifier(character, Violent):
            stat.dmg_crit += min(stat.crit, Violent.CAP)
        for option in (Quick, Charged):
            if has_node_modifier(character, option):
                multiplier *= option.MULTIPLIER
        multiplier *= _range_multiplier(context.battle_state, character)
        if has_node_modifier(character, FinalCollapse):
            multiplier *= FinalCollapse.MULTIPLIER
        stat.damage_multiplier *= multiplier


def _range_multiplier(battle_state, character):
    target = target_state(battle_state)
    ratio = None if target is None else target.hp / target.max_hp
    if has_node_modifier(character, Gap):
        if ratio is None or 0.20 <= ratio <= 0.80:
            return Gap.MULTIPLIER
    if has_node_modifier(character, Ends):
        if ratio is None or ratio < 0.20 or ratio >= 0.80:
            return Ends.MULTIPLIER
    return 1.0


class _ChainState:
    def __init__(self):
        self.chance = Chain.BASE_CHANCE


class IllusionCollapseCore(Modifier):
    """幻滅の衝撃の発動（リキャストと連発の追加発動）と、発動に付く効果（蝕痕・弱体化）。"""

    RECAST = 5.0

    def psychoscope_ready_time(self, battle_state):
        """固有効果が次に発動できる時刻（ローテーションの条件 `("psychoscope", ...)` が読む）。"""
        state = getattr(battle_state, "_illusion_collapse_cd", None)
        return None if state is None else state.ready_time

    def on_hit(self, context, result, simulator):
        if isinstance(context.skill, IllusionImpact):
            return
        character = simulator.character
        recast = self.RECAST
        for option in (Quick, Charged):
            if has_node_modifier(character, option):
                recast = option.RECAST
        if not cooldown(simulator.state, "_illusion_collapse_cd").trigger(
            simulator.state.time, recast,
        ):
            return
        violent = has_node_modifier(character, Violent)
        simulator.trigger_skill(IllusionImpact(violent))
        if has_node_modifier(character, Chain) and self._chain(simulator):
            simulator.trigger_skill(IllusionImpact(violent))
        if has_node_modifier(character, Erosion):
            simulator.buff_manager.refresh(ErosionBuff(), Erosion.DURATION)
        if has_node_modifier(character, Weaken):
            counter(simulator.state, "_illusion_collapse_weaken").value = simulator.state.time + Weaken.DURATION

    def _chain(self, simulator):
        if simulator.accumulate_events:
            return progress(simulator.state, "_illusion_collapse_chain").take(
                Chain.MEAN_CHANCE, 1.0,
            )
        state = state_of(simulator.state, "_illusion_collapse_chain_state", _ChainState)
        if simulator.random("illusion_collapse_chain").random() < state.chance:
            state.chance = Chain.BASE_CHANCE
            return True
        state.chance = min(1.0, state.chance + Chain.STEP)
        return False


# ---------------------------------------------------------------- 分岐A

class Precise(Modifier):
    """精: 器用さ1%ごとに幻滅の衝撃のダメージ+2%（最大140%）。"""

    PER_RATE = 2.0
    CAP = 1.40


class Swift(Modifier):
    """急: ファスト1%ごとに幻滅の衝撃のダメージ+2%（最大140%）。"""

    PER_RATE = 2.0
    CAP = 1.40


class Fortunate(Modifier):
    """幸: 幸運1%ごとに幻滅の衝撃の倍率+80%（最大+5600%）。"""

    RATIO_PER_RATE = 80.0
    CAP = 56.0


class Violent(Modifier):
    """暴: 幻滅の衝撃が必ず会心し、会心1%ごとに会心ダメージ+1%（最大70%）。"""

    CAP = 0.70


# ---------------------------------------------------------------- 分岐B

class Chain(Modifier):
    """連発: 20%で1回追加発動（外れるごとに+20%、発動で20%に戻る）。"""

    BASE_CHANCE = 0.20
    STEP = 0.20
    # 20%→40%→…→100% の繰り返しで、1回あたりの発動率の平均は 1 / 2.5104
    MEAN_CHANCE = 1 / (1 + 0.8 + 0.8 * 0.6 + 0.8 * 0.6 * 0.4 + 0.8 * 0.6 * 0.4 * 0.2)


class Quick(Modifier):
    """即発: リキャスト3秒、ダメージ0.8倍。"""

    RECAST = 3.0
    MULTIPLIER = 0.8


class Charged(Modifier):
    """チャージ: リキャスト10秒、ダメージ3倍。"""

    RECAST = 10.0
    MULTIPLIER = 3.0


# ---------------------------------------------------------------- 分岐D

class ErosionBuff(Modifier):
    affects_recast_speed = False

    def modify_active_final(self, context):
        context.final_stat.dmg_genmou += Erosion.DMG_GENMOU


class Erosion(Modifier):
    """蝕痕: 幻滅の衝撃の発動後6秒間、自分の祈願ダメージ+10%。"""

    DURATION = 6.0
    DMG_GENMOU = 0.10


class Resolve(Modifier):
    """毅然: 発動後6秒間、祈願ダメージ軽減+10%（被ダメージのモデルが無いので効かない）。"""


class Weaken(Modifier):
    """弱体化: 対象の被祈願ダメージ+2%（重複不可）。幻滅の衝撃が出てから6秒間（出るたびに6秒に戻る）。"""

    DMG_GENMOU = 0.02
    DURATION = 6.0

    def modify_final(self, context):
        # 値は消える時刻
        if context.battle_state.time < counter(context.battle_state, "_illusion_collapse_weaken").value:
            context.final_stat.dmg_genmou += self.DMG_GENMOU


# ---------------------------------------------------------------- 分岐E・終

class Gap(Modifier):
    """間隙: HP20〜80%の対象へ幻滅の衝撃のダメージ1.35倍。"""

    MULTIPLIER = 1.35


class Ends(Modifier):
    """終始: HP20%未満か80%以上の対象へ幻滅の衝撃のダメージ1.5倍。"""

    MULTIPLIER = 1.5


class FinalCollapse(Modifier):
    """終焉の幻滅: 幻滅の衝撃のダメージ2倍。"""

    MULTIPLIER = 2.0


ILLUSION_COLLAPSE = oath_pattern(
    id=PREFIX,
    display_name="幻滅の崩界",
    core=node(f"{PREFIX}_core", "幻滅の衝撃", IllusionCollapseCore()),
    branches=(
        branch(PREFIX, "a",
               node(f"{PREFIX}_precise", "精", Precise()),
               node(f"{PREFIX}_swift", "急", Swift()),
               node(f"{PREFIX}_fortunate", "幸", Fortunate()),
               node(f"{PREFIX}_violent", "暴", Violent())),
        branch(PREFIX, "b",
               node(f"{PREFIX}_chain", "連発", Chain()),
               node(f"{PREFIX}_quick", "即発", Quick()),
               node(f"{PREFIX}_charged", "チャージ", Charged())),
        branch(PREFIX, "d",
               node(f"{PREFIX}_erosion", "蝕痕", Erosion()),
               node(f"{PREFIX}_resolve", "毅然", Resolve()),
               node(f"{PREFIX}_weaken", "弱体化", Weaken())),
        branch(PREFIX, "e",
               node(f"{PREFIX}_gap", "間隙", Gap()),
               node(f"{PREFIX}_ends", "終始", Ends())),
    ),
    capstone=node(f"{PREFIX}_final", "終焉の幻滅", FinalCollapse()),
)
