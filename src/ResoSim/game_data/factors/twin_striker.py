"""S4 のツインストライカーの幻影因子（出典は スタレゾふぁん！の S4 限定効果まとめ）。

第六感（`JOB`）X1〜X8・クラス防御（`JOB_STASIS`）X1〜X2・特異点（`SINGULARITY`）X1〜X4。本体の効果は
グレードで変わらない（`phantom.py`）。

**入れていないもの**（このシミュレーターに無い仕組みが相手）:
- クラス防御X1・X2（祈願ダメージ軽減）
- 特異点X2 の範囲+2m

双炎型の仕組み（流星火・鬼火・ラースアクスのイラプション）に関わるもの（第六感X2・X3、特異点X1・X2）は
双炎型（`job_passives/twin_striker_formless.py`・`skills/twin_striker_formless_effects.py`）が読む。

**仮**:
- 第六感X1 の「会心ダメージ180%で固定」は、イラプションの会心ダメージ（`dmg_crit`）を 0.8 に置く
  （会心ダメージを足すほかの効果は効かない）
- 特異点X3 の「会心1%につき会心ダメージ+3%」は最後の一撃の会心ダメージに足す。会心率は、バフの分と会心率に掛かる割合まで
  入れた後の値で見る
- 特異点X2 の幸運・器用さも、バフの分まで入れた後の値で見る
- 第六感X8 は発動したフレイムスピン（重なってダメージが出なかったものも含む）を数える
- 第六感X2 の流星火のイラプションは、ほかの発動元と同じく流星火のヒットごとに抽選し、倍率は
  流星火の倍率×(30%＋器用さ%)（双炎型のイラプションの式）
- 特異点X1 の「発生確率2倍」は、ラースアクス（2〜4段目も）から出るイラプションの各段の確率を2倍にする
"""

from game_data.battle_helpers import alive_targets, count_active, counter, equipped_skill
from game_data.factors.factor_type import FactorType
from game_data.factors.phantom import PhantomFactor, phantom_grades
from game_data.skills.twin_striker_common import BurningGear
from game_data.skills.twin_striker_formless_effects import summon_meteor
from game_data.skills.twin_striker_crimson import (
    FinalStrike, FlameSpin, Ignition, try_trigger_flame_spin,
)


class _SixthSense(PhantomFactor):
    factor_type = FactorType.JOB


class _ClassStasis(PhantomFactor):
    factor_type = FactorType.JOB_STASIS


class _Singularity(PhantomFactor):
    factor_type = FactorType.SINGULARITY


def _genmou_for(context, skill_name, amount):
    name = context.skill.name
    if name is not None and name.startswith(skill_name):
        context.final_stat.dmg_genmou += amount


# ---------------------------------------------------------------- 第六感

class SixthSenseX1(_SixthSense):
    """イラプションは必ず会心になり、会心ダメージは180%で固定される

    **必ず会心になるのはイラプション本体だけ**で、イラプションから出た幸運の一撃の会心率は上げる前のまま
    （双炎型の実測5つで、必ず会心のイラプションから出た幸運の一撃の会心は約1600回中1回以下）。
    """
    BASE_NAME = "twin_striker_s4_sixth_x1"
    CRIT_DAMAGE = 0.80

    def modify_final(self, context):
        if context.skill.name == "eruption":
            stat = context.final_stat
            before = stat.crit
            stat.crit = max(before, 1.0)
            stat.lucky_crit -= stat.crit - before    # 幸運の一撃の会心率は変えない

    def modify_settled(self, context):
        # 固定なので、会心ダメージを足す効果がすべて済んだ後で置き換える
        if context.skill.name == "eruption":
            context.final_stat.dmg_crit = self.CRIT_DAMAGE
            context.final_stat.crit_excess_dmg_crit = 0.0    # 超過分の変換も置き換わる


class SixthSenseX2(_SixthSense):
    """流星火でイラプションが発生する（双炎型のイラプションの発動元に流星火が加わる。双炎型の `eruption_sources` が読む）"""
    BASE_NAME = "twin_striker_s4_sixth_x2"
    ERUPTION_SOURCES = ("hellfire_meteor",)


class SixthSenseX3(_SixthSense):
    """ツインラッシュがメイン対象に命中すると流星火が発動する（1ヒットにつき1つ）

    S4双炎型3分320 で第六感X1 を X3 に替えた測定（エンカウンター48）で、X3 から出た流星火（敵に付く記録の
    Hellfire Meteor・SourceConfigId 3060480）が68回で、ツインラッシュの68ヒット（34回の発動）と同じ数だった。
    """
    BASE_NAME = "twin_striker_s4_sixth_x3"
    TRIGGER_SKILL = "twin_rush"

    def on_hit(self, context, result, simulator):
        if context.skill.name == self.TRIGGER_SKILL:
            summon_meteor(simulator)


class SixthSenseX4(_SixthSense):
    """バーニングギア中、イラプションの1・2・3段目の発生確率が各+20%、イラプションの最終ダメージ-40%

    最終ダメージ-40% は熱き戦意の最終ダメージ+20%と足し合わず、別に掛かる（×0.6。`FinalStat.damage_multiplier`）。
    S4炎舞3分320金の実測: 熱き戦意とギアが重なる時間帯のイラプション÷同じ時刻のラッシュは、足す形（0.8）の計算より
    約6%低く、熱き戦意の最中にギアが切れる境目の跳ね方は掛ける形（0.72）と1.5%以内で合う。
    """
    BASE_NAME = "twin_striker_s4_sixth_x4"
    STAGE_BONUS = 0.20
    FINAL_DMG = -0.40

    def eruption_stage_bonus(self, simulator):
        return self.STAGE_BONUS if count_active(simulator.state, BurningGear.Buff) else 0.0

    def modify_final(self, context):
        if context.skill.name == "eruption" and count_active(
                context.battle_state, BurningGear.Buff):
            context.final_stat.damage_multiplier *= 1 + self.FINAL_DMG


class SixthSenseX5(_SixthSense):
    """バーニングラッシュの会心1回ごとに溜まる「最後の一撃」の最終ダメージボーナスが×6（上限はそのまま）"""
    BASE_NAME = "twin_striker_s4_sixth_x5"
    FINAL_STRIKE_BONUS_MULTIPLIER = 6      # `FinalStrike.modify_final` が読む


class SixthSenseX6(_SixthSense):
    """イグニッション中、炎舞ゲージの獲得効率+50%"""
    BASE_NAME = "twin_striker_s4_sixth_x6"
    GAUGE_UP = 0.50

    def modify_final(self, context):
        if count_active(context.battle_state, Ignition.Buff):
            context.final_stat.crimson_gauge_up += self.GAUGE_UP


class SixthSenseX7(_SixthSense):
    """バーニングクロスの使用時にフレイムスピンが発動する。フレイムスピンが追加で命中した対象1体につき
    ダメージ+5%（最大50%）。

    ダメージの分は**すべてのフレイムスピン**（炎舞奥義で出たものも）に乗り、汎用の区分（特殊攻撃のスタックと
    同じ足し算の区分）に入る。S4炎舞3分5体の実測で、5体に当たるスピンの1ヒットが X7 で出た回も炎舞奥義の回も
    同じ値で、計算（この効果なし）の ×1.1355、特殊攻撃の3スタックがある敵と無い敵の比が 0.9023（この区分に
    +0.18〜0.20 で合う。最終ダメージ・祈りダメージの区分なら比は変わらない）。1体なら0（S4炎舞3分320紫 と合う）。
    """
    BASE_NAME = "twin_striker_s4_sixth_x7"
    PER_EXTRA_TARGET = 0.05
    MAX_BONUS = 0.50

    def on_cast(self, skill, simulator):
        if skill.name == "burning_cross":
            try_trigger_flame_spin(simulator)

    def modify_final(self, context):
        if context.skill.name != "flame_spin":
            return
        extra = alive_targets(context.battle_state, context.skill, context.attack) - 1
        if extra > 0:
            context.final_stat.skill_dmg_bonus += min(self.MAX_BONUS, self.PER_EXTRA_TARGET * extra)


class SixthSenseX8(_SixthSense):
    """フレイムスピンを3回発動するごとに、究極スキルの残りリキャスト-2秒"""
    BASE_NAME = "twin_striker_s4_sixth_x8"
    SPINS = 3
    REDUCTION = 2.0

    def on_cast(self, skill, simulator):
        if not isinstance(skill, FlameSpin):
            return
        spins = counter(simulator.state, "_twin_striker_s4_sixth_x8")
        spins.value += 1
        if spins.value < self.SPINS:
            return
        spins.value -= self.SPINS
        ultimate = equipped_skill(simulator.character, "vortex_impact")
        if ultimate is not None:
            simulator.state.recasts.reduce(ultimate, self.REDUCTION, simulator.state.time)


# ---------------------------------------------------------------- クラス防御

class ClassStasisX1(_ClassStasis):
    """炎魂1スタックごとに祈願ダメージ軽減+2%（被ダメージのモデルが無いので効かない）"""
    BASE_NAME = "twin_striker_s4_class_stasis_x1"


class ClassStasisX2(_ClassStasis):
    """バーニングギアかイグニッション中、祈願ダメージ軽減+15%（効かない）"""
    BASE_NAME = "twin_striker_s4_class_stasis_x2"


# ---------------------------------------------------------------- 特異点

class SingularityX1(_Singularity):
    """ラースアクスによるイラプションの発生確率2倍、ラースアクスの祈願ダメージ+40%"""
    BASE_NAME = "twin_striker_s4_singularity_x1"
    DMG_GENMOU = 0.40
    WRATH_AXE_ERUPTION_CHANCE_MULTIPLIER = 2      # 双炎型の `FormlessRank.on_hit` が読む

    def modify_final(self, context):
        _genmou_for(context, "wrath_axe", self.DMG_GENMOU)


class SingularityX2(_Singularity):
    """アクススパイラルのスタミナ消費-50%・範囲+2m、アクススパイラル（と鬼火）の祈願ダメージ+（幸運%×2＋器用さ%×2）

    S4双炎型の3分間の実測で、鬼火は×2で1ヒットが合う。アクススパイラルも、ブラックランドフォックス（器用さ+）の
    有る回と無い回の1ヒットの比から×1.9 と出て、説明どおりの×2 とした。

    **この因子を着けているとアクススパイラルの1ヒットが説明の倍率・固定値の `AXE_SPIRAL_HIT_SHARE`＝4/7 倍になる**（説明に無い。倍率と固定値の両方に掛かることは、攻撃力を変えた実測で確かめた）。
    S4双炎型の3分間の実測2つから: X2 を着けた測定では 4/7 で1ヒット（と、アクススパイラルから出たイラプション）が合い、
    X2 を特異点X1 に替えたほかは同じビルドの測定では、1ヒットが説明どおり（4/7 の計算の 1.78倍＝ほかのスキルと同じ 約1.01 のずれ）だった。
    1回の継続のヒットは X2 で18（スタミナ130×9回転）、無しで8（260×4回転）。4/7 の意味は分からない。
    `damage_multiplier`（倍率・固定値の両方に掛けるのと同じ）で掛け、イラプションの倍率・固定値には双炎型の `FormlessRank.on_hit` が掛ける。
    """
    BASE_NAME = "twin_striker_s4_singularity_x2"
    AXE_SPIRAL_STAMINA_RATE = 0.5
    AXE_SPIRAL_PER_RATE = 2
    ONI_BI_PER_RATE = 2
    AXE_SPIRAL_HIT_SHARE = 4 / 7      # 双炎型の `FormlessRank.on_hit` も読む

    def modify_settled(self, context):
        stat = context.final_stat
        rates = stat.luck + stat.mastery
        _genmou_for(context, "axe_spiral", self.AXE_SPIRAL_PER_RATE * rates)
        _genmou_for(context, "oni_bi", self.ONI_BI_PER_RATE * rates)
        name = context.skill.name
        if name is not None and name.startswith("axe_spiral"):
            stat.damage_multiplier *= self.AXE_SPIRAL_HIT_SHARE


class SingularityX3(_Singularity):
    """炎舞一閃の最終ダメージボーナスの上限を撤廃、会心1%につき「最後の一撃」の会心ダメージ+3%"""
    BASE_NAME = "twin_striker_s4_singularity_x3"
    CRIT_DAMAGE_PER_RATE = 3.0
    FINAL_STRIKE_CAPPED = 0                # 上限なし（`FinalStrike.modify_final` が読む）

    def modify_settled(self, context):
        skill = context.skill
        if not isinstance(skill, FinalStrike):
            return
        stat = context.final_stat
        stat.dmg_crit += self.CRIT_DAMAGE_PER_RATE * stat.crit


class SingularityX4(_Singularity):
    """炎舞血脈スタックの獲得数2倍、バーニングラッシュの祈願ダメージ+20%"""
    BASE_NAME = "twin_striker_s4_singularity_x4"
    BLOODLINE_GAIN_MULTIPLIER = 2
    DMG_GENMOU = 0.20

    def modify_final(self, context):
        if context.skill.name == "burning_rush":
            context.final_stat.dmg_genmou += self.DMG_GENMOU


TWIN_STRIKER_FACTORS = tuple(
    grade
    for base in (
        SixthSenseX1, SixthSenseX2, SixthSenseX3, SixthSenseX4,
        SixthSenseX5, SixthSenseX6, SixthSenseX7, SixthSenseX8,
        ClassStasisX1, ClassStasisX2,
        SingularityX1, SingularityX2, SingularityX3, SingularityX4,
    )
    for grade in phantom_grades(base)
)
