"""祈願心相晶「戦意激動」（大陸版の名前は战意激荡。タンク向け）。

固有効果: ダメージを与えた敵に祈り強度×2000%の範囲固定ダメージ（器用さ1%ごとに+5%、最大300%）を与え、
自分に「戦意」を1スタック（10秒に1回まで）。戦意1スタックごとに固定ダメージ+6%（最大10スタック）。

分岐の選択肢と効果は下のノードの定義に書いてある。

E（熱血鍛身／鉄意護身。最大HP/物理防御+0.75%×戦意）は戦闘中に最大HPが変わる効果で、最大HPは戦闘開始時に確定するので載せていない。

**仮**:
- 戦闘中ずっと静止している（戦意は移動・ジャスト回避で減らない）
- 「10秒に1回まで」は固定ダメージと戦意の両方に掛かる
- 固定ダメージは祈り強度に比例する固定ダメージ（`Skill.scaling == "season_strength"`）で、最大HP・物理防御の
  加算分は発動した時点の値を固定値として足す
- 固定ダメージの器用さは、バフの分まで入れた後の値で見る
- 戦意削減（対象の攻撃力ダウン）は被ダメージのモデルが無いので入れていない
"""

from game_data.battle_helpers import cooldown, counter
from game_data.factor_patterns.oath import (
    OathStrike, branch, has_node_modifier, node, oath_pattern,
)
from game_data.skills.skill import Attack
from model.modifier import Modifier


PREFIX = "battle_will"
_STACKS = "_battle_will_stacks"


def will_stacks(battle_state):
    return counter(battle_state, _STACKS).value


def _max_stacks(character):
    return BattleWillCore.MAX_STACKS + (
        RaisedLimit.EXTRA if has_node_modifier(character, RaisedLimit) else 0
    )


def _gain_stack(simulator):
    stacks = counter(simulator.state, _STACKS)
    stacks.value = min(_max_stacks(simulator.character), stacks.value + 1)


class WillShock(OathStrike):
    """戦意激動の固定ダメージ。"""

    name = "battle_will_shock"
    scaling = "season_strength"
    can_crit = False
    RATIO = 20.0
    MASTERY_PER_RATE = 5.0
    MASTERY_CAP = 3.0
    PER_STACK = 0.06

    def __init__(self, fixed=0.0):
        self.attacks = (Attack(ratio=self.RATIO, fixed=fixed),)

    def modify_settled(self, context):
        stat = context.final_stat
        stat.damage_multiplier *= (
            1 + min(self.MASTERY_PER_RATE * stat.mastery, self.MASTERY_CAP)
        ) * (1 + self.PER_STACK * will_stacks(context.battle_state))


class TenfoldRoar(OathStrike):
    """十重崩撃: 最大HP10%＋物理防御800%の単体固定ダメージ。"""

    name = "battle_will_tenfold_roar"
    scaling = "season_strength"
    can_crit = False

    def __init__(self, fixed):
        self.attacks = (Attack(ratio=0.0, fixed=fixed),)


class BattleWillCore(Modifier):
    INTERVAL = 10.0
    MAX_STACKS = 10

    def on_battle_start(self, simulator):
        if not has_node_modifier(simulator.character, PainResolve):
            return

        def tick(sim):
            if not sim.battle_ongoing():
                return False
            _gain_stack(sim)
            return True

        simulator.schedule_periodic(PainResolve.INTERVAL, tick)

    def on_hit(self, context, result, simulator):
        if isinstance(context.skill, (WillShock, TenfoldRoar)):
            return
        character = simulator.character
        stat = context.final_stat
        now = simulator.state.time
        stacks = will_stacks(simulator.state)
        if cooldown(simulator.state, "_battle_will_cd").trigger(now, self.INTERVAL):
            fixed = 0.0
            if stacks >= SixfoldQuake.MIN_STACKS:
                if has_node_modifier(character, SixfoldQuake):
                    fixed += SixfoldQuake.HP_RATE * stat.hp
                if has_node_modifier(character, BoilingSpirit):
                    fixed += BoilingSpirit.DEFENSE_RATE * stat.defense
            simulator.trigger_skill(WillShock(fixed))
            _gain_stack(simulator)
        if (has_node_modifier(character, TenfoldCollapse)
                and stacks >= TenfoldCollapse.MIN_STACKS
                and cooldown(simulator.state, "_battle_will_roar_cd").trigger(
                    now, TenfoldCollapse.INTERVAL)):
            simulator.trigger_skill(TenfoldRoar(
                TenfoldCollapse.HP_RATE * stat.hp
                + TenfoldCollapse.DEFENSE_RATE * stat.defense
            ))


class StandFirm(Modifier):
    """不動蓄力: 被弾で発動間隔-1秒（被弾のモデルが無いので効かない）。"""


class PainResolve(Modifier):
    """傷痛奮起: 静止中15秒ごとに戦意+1。"""

    INTERVAL = 15.0


class SixfoldQuake(Modifier):
    """六重激震: 戦意3以上で固定ダメージに最大HPの7%を加算。"""

    MIN_STACKS = 3
    HP_RATE = 0.07


class BoilingSpirit(Modifier):
    """闘気沸騰: 戦意3以上で固定ダメージに物理防御力の240%を加算。"""

    DEFENSE_RATE = 2.40


class RaisedLimit(Modifier):
    """激情上限: 戦意の上限+2。"""

    EXTRA = 2


class Lingering(Modifier):
    """余剰持続: 戦意が減るとき30%で返還（静止中は減らないので効かない）。"""


class TenfoldCollapse(Modifier):
    """十重崩撃: 戦意8以上で攻撃時、最大HP10%＋物理防御800%の単体固定ダメージ（3秒に1回）。"""

    MIN_STACKS = 8
    INTERVAL = 3.0
    HP_RATE = 0.10
    DEFENSE_RATE = 8.0


BATTLE_WILL = oath_pattern(
    id=PREFIX,
    display_name="戦意激動",
    core=node(f"{PREFIX}_core", "戦意激動", BattleWillCore()),
    branches=(
        branch(PREFIX, "a",
               node(f"{PREFIX}_stand_firm", "不動蓄力", StandFirm()),
               node(f"{PREFIX}_pain_resolve", "傷痛奮起", PainResolve())),
        branch(PREFIX, "b",
               node(f"{PREFIX}_sixfold", "六重激震", SixfoldQuake()),
               node(f"{PREFIX}_boiling", "闘気沸騰", BoilingSpirit())),
        branch(PREFIX, "d",
               node(f"{PREFIX}_raised_limit", "激情上限", RaisedLimit()),
               node(f"{PREFIX}_lingering", "余剰持続", Lingering())),
    ),
    capstone=node(f"{PREFIX}_final", "十重崩撃", TenfoldCollapse()),
)
