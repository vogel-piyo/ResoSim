"""炎舞の常在機構「炎舞型」と共通アビリティ（台湾版のゲーム内表示から）。

炎舞回復: メイン対象に命中すると、与えたダメージの1%が炎舞ゲージになる。
炎舞ゲージの上限は攻撃力×100（ジョブの `ResourceDefinition.maximum_atk_multiplier`）。
ゲージが満タンだと、次にダメージを与えたときに**熱き戦意**になる: ゲージは回復せず毎秒4%ずつ減り、最終ダメージ+20%
（ほかの最終ダメージとは掛け合わさる。`FinalStat.add_final_dmg`）。
熱き戦意の間、ゲージを見る効果はゲージを100%とみなす（`battle_helpers.crimson_gauge_percent`）。
アビリティ「紅蓮の覚悟」を取っていると、満タンでも自動では入らず、究極スキルの使用時にゲージが満タンなら入る。

**仮**:
- 熱き戦意はゲージが0になったら終わる（戦闘から離れると終わる、の方はモデルに無い）
- 減るのは1秒ごとに4%ずつ（区切りは熱き戦意に入ってから1秒ごと）。減った分は怒炎狂鋭・一の「ゲージを失う」に数える
- 攻撃力×100 の攻撃力は戦闘開始時の値（HP と同じく以後の変動に追従しない）
"""

from game_data.battle_helpers import CRIMSON_BOILING, crimson_boiling, resource, state_of
from game_data.job_passives.twin_striker_common import TwinStrikerCommonPassive
from model.modifier import Modifier


class _Boiling:
    def __init__(self):
        self.active = False


def notify_equipment(simulator, hook_name):
    """装備のセット効果のうち `hook_name` を持つものを呼ぶ（熱き戦意・イグニッションの節目。S4 のレイド装備の4部位）。"""
    for modifier in simulator.character.equipment_modifiers or ():
        hook = getattr(modifier, hook_name, None)
        if hook is not None:
            hook(simulator)


def start_boiling(simulator):
    """熱き戦意に入る（入っていれば何もしない）。ゲージが0になるまで毎秒4%減らす。"""
    boiling = state_of(simulator.state, CRIMSON_BOILING, _Boiling)
    if boiling.active:
        return
    boiling.active = True

    def drain(sim):
        gauge = sim.state.resources.get("crimson_gauge")
        if gauge.current > 0:
            sim.spend_resource(
                "crimson_gauge", gauge.maximum * CrimsonGaugeConversion.BOILING_DRAIN, source="boiling",
            )
        if gauge.current <= 1e-9 or not sim.battle_ongoing():
            boiling.active = False
            notify_equipment(sim, "on_crimson_boiling_end")
            return False
        return True

    simulator.schedule_periodic(CrimsonGaugeConversion.BOILING_TICK, drain)

    notify_equipment(simulator, "on_crimson_boiling")


def gauge_is_full(battle_state):
    gauge = resource(battle_state, "crimson_gauge")
    return gauge is not None and gauge.maximum > 0 and gauge.current >= gauge.maximum - 1e-6


class CrimsonGaugeConversion(Modifier):
    """アビリティ「炎舞型」: 与えたダメージの1%が crimson_gauge に変換される。満タンの次のダメージで熱き戦意。

    アビリティツリーの最上部にあるノードだが、炎舞の型を選べば必ず取るものなので
    選択させず Job.passives に載せる（消費する1ポイントは
    AbilityPattern.fixed_first_half_points が持つ）。
    率は定数を直書きせず WorkingStat 経由で積むので、「回復効果+X%」は
    working_stat.crimson_gauge_up に加算すれば、ここを触らずに乗る。
    """

    name = "crimson_gauge_conversion"

    # 与ダメージのうちゲージへ変換される割合
    RATE = 0.01

    # このスキルの与ダメージはゲージに変換されない
    EXCLUDED_SKILLS = ()

    BOILING_FINAL_DMG = 0.20
    BOILING_DRAIN = 0.04
    BOILING_TICK = 1.0

    def modify_raw(self, context):
        context.working_stat.crimson_gauge_rate += self.RATE

    def modify_final(self, context):
        if crimson_boiling(context.battle_state):
            context.final_stat.add_final_dmg(self.BOILING_FINAL_DMG)

    def on_hit(self, context, result, simulator):
        if crimson_boiling(simulator.state):
            return      # 熱き戦意の間はゲージが回復しない
        if gauge_is_full(simulator.state):
            # 満タンで迎えたダメージで熱き戦意に入る（紅蓮の覚悟があれば究極スキルの使用で入る）
            from game_data.abilities.twin_striker_crimson import CrimsonResolve
            if not any(isinstance(a, CrimsonResolve) for a in simulator.character.abilities or ()):
                start_boiling(simulator)
            return

        # on_hit は Attack 1ヒットごとに呼ばれるので「与ダメージの割合」の意味と一致する
        # （発動単位で数えたい効果は on_cast を使うこと）。expected_damage=True のときは
        # result.damage が期待値になるため、ゲージも期待値ベースで溜まる。
        if context.skill.name in self.EXCLUDED_SKILLS:
            return

        # 率そのもの・回復効果・最終効果の3項は畳み込まずに FinalStat に載っているので、
        # 読むときに conversion() を通す（modify_final の段でも積まれるため）。
        rate = context.final_stat.crimson_gauge_conversion()
        if rate <= 0:
            return

        # 変換されるのはそのヒットの主対象へのダメージだけ（新品のかかし5体へのラーヴァ1回の実測）。
        # 敵ごとに別々のヒットになるもの（イラプション）はそれぞれがその敵へのヒットなので全員分
        damage = result.damage if context.skill.separate_target_hits else result.primary_damage
        simulator.gain_resource(
            "crimson_gauge", damage * rate * self._without_crit_conversion(context, result, simulator), source=self,
        )

    @staticmethod
    def _without_crit_conversion(context, result, simulator):
        """イゴレウスの「会心率60%を超えた分を会心ダメージへ」で増えた分を除く割合（仮）。

        S4炎舞3分320金幻夢2の録画のゲージの表示で、イグニッションとイゴレウスが重なっている間（会心率が60%を大きく超える）だけ
        ゲージの伸びが与ダメージの1%より遅く（0.92〜0.935倍）、どちらか一方の間は1%どおりだった。変換で増えた分を数えないとすると
        320紫（イゴレウスなし）・320金・5体の満タンまでの量がおおむね合う（幻夢2 では足りない分の約半分）。
        会心の一撃のダメージを (1+会心ダメージ−変換の分)÷(1+会心ダメージ) にする。期待値モードは会心率で重み付けした割合。
        幸運の一撃の部分も同じ割合で減らす（近似）。
        """
        stat = context.final_stat
        delta = getattr(stat, "crit_excess_dmg_crit", 0.0)
        if not delta:
            return 1.0
        skill = context.skill
        if getattr(skill, "flat_damage", None) is not None:
            return 1.0      # 実ダメージの決まった追加発動は会心の判定をしない
        if not skill.always_crit and not skill.can_crit:
            return 1.0
        crit_multiplier = 1 + stat.dmg_crit
        if simulator.expected_damage:
            crit = 1.0 if skill.always_crit else min(max(stat.crit, 0.0), 1.0)
            whole = 1 - crit + crit * crit_multiplier
            return (whole - crit * delta) / whole
        return (crit_multiplier - delta) / crit_multiplier if result.critical else 1.0


class TwinStrikerCrimsonPassive(TwinStrikerCommonPassive):
    """炎舞の共通アビリティーツリー前半。

    「紅蓮」の炎舞型の効果（炎魂が最大なら炎舞回復効果+10%）はゲージの回復に効いていない。
    S4炎舞3分320紫の実測: 熱き戦意（Bloodboil）に入った127.914秒までの与ダメージ 59.75M の1.0%＝597.5k が、計算のゲージの上限
    （攻撃力5960×100＝596.1k）と0.24%以内で一致する。+10%（1.1%）だと計算は119.07秒（与ダメージ54.31M）で満タンになり、実測より
    約9秒早く熱き戦意に入っていた。予告に紅蓮の変更は書かれていないので、効果が消えたのか別の効果になったのかは分からない（仮）。
    """

    def apply_max_soul_bonus(self, context):
        pass


# Job.passives へ載せる共有インスタンス（可変状態を持たせないこと）。
# 順序は gather_modifiers の並び順になるので、共通アビリティの modify_final が
# 見る crit/luck の比較に影響する。並べ替えないこと。
CRIMSON_GAUGE_CONVERSION = CrimsonGaugeConversion()
TWIN_STRIKER_CRIMSON_PASSIVE = TwinStrikerCrimsonPassive()

TWIN_STRIKER_CRIMSON_PASSIVES = (
    CRIMSON_GAUGE_CONVERSION,
    TWIN_STRIKER_CRIMSON_PASSIVE,
)
