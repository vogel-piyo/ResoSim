"""双炎型（Twin Striker Formless）のアビリティ。

出典はゲーム内の表示（S3）・ヘイグの表・maxroll の英語の説明（英語名は各クラスの docstring）。S4 で効果が変わったのは
日本版のアップデート予告の2つ（無上の戦域 0.2%→0.26%・幸運の連刃がイラプションにも）で、ほかは S3 のまま（仮）。
多重炎斬・霊火刈奪は炎舞と同じ効果（`MultiFlameSlash`・`SpiritFireHarvest`）。鬼火・狂炎・フレアバースト・流星火の仕組みは
`skills/twin_striker_formless_effects.py`。
アビリティ「双炎型」そのものは型を選べば必ず取るので Job.passives
（`job_passives/twin_striker_formless.py` の `FormlessRank`）にある。

**可変状態を Ability インスタンスに持たせないこと**（ノードはモジュールレベルのシングルトン）。
"""

from game_data.abilities.ability import Ability
from game_data.abilities.twin_striker_crimson import BurnAttack, MultiFlameSlash, SpiritFireHarvest
from game_data.battle_helpers import (
    add_stacks,
    count_active,
    counter,
    equipped_skill,
    lucky_events,
    roll_chance,
    snapshot,
    state_of,
)
from game_data.job_passives.twin_striker_formless import (
    RANK_RECAST_SKILLS,
    RANK_S,
    base_skill_name,
    formless_rank,
)
from game_data.skills.twin_striker_common import BurningGear, gain_frame_energy
from game_data.skills.twin_striker_formless import CRIMSON_BLOW, CRIMSON_BLOW_2, arm_crimson_blow
from game_data.skills.twin_striker_formless_effects import (
    add_kyouen,
    apply_oni_bi,
    summon_meteor,
)
from model.modifier import Modifier


class _PactState:
    def __init__(self):
        self.armed = False


class FlameAxePact(Ability):
    """炎斧の契約

    ツインラッシュを発動した後、次のマスタリースキルの最終ダメージ+20%、ただし会心確率は半減する。

    - 「次のマスタリースキル」はツインラッシュ以外の、攻撃を持つマスタリースキル（仮。バーニングギアのように
      攻撃の無いスキルで消えるのかは分からない）。ツインラッシュをもう一度使っても次の1回のまま
    - 効果はその発動の攻撃すべてに乗る（アクススパイラルの継続中のヒットも）。発動の瞬間に決まるので
      snapshot で受け渡す
    - **ラースアクスは1段目だけ**に乗り、2〜4段目には乗らない（S4双炎型の3分間の実測: 契約の付いた回は
      1段目に対する2・3・4段目が 900/720÷1.2・1080/720÷1.2 ＝ 1.042・1.25 倍、付いていない回は 1.25・1.5 倍。
      会心率も1段目だけ低い）。続きの段は契約を使わない（仮）
    """
    EFFECT = "ツインラッシュの発動後、次のマスタリースキルの最終ダメージ+20%。ただし会心確率は半減する。"

    name = "formless_flame_axe_pact"

    TRIGGER_SKILL = "twin_rush"
    FINAL_DMG_BONUS = 0.20
    CRIT_RATE = 0.5
    APPLIED = "_formless_flame_axe_pact_applied"

    def on_cast(self, skill, simulator):
        state = state_of(simulator.state, "_formless_flame_axe_pact", _PactState)
        if skill.name == self.TRIGGER_SKILL:
            state.armed = True
            return
        if skill.skill_type != "mastery" or not skill.attacks:
            return
        if base_skill_name(skill) != skill.name:
            # ラースアクスの続きの段は契約を使わず、乗りもしない
            return
        snapshot(simulator.state, self.APPLIED).put(skill.name, 1.0 if state.armed else 0.0)
        state.armed = False

    def modify_final(self, context):
        if context.skill.skill_type != "mastery":
            return
        if not snapshot(context.battle_state, self.APPLIED).get(context.skill.name):
            return
        context.final_stat.final_dmg_bonus += self.FINAL_DMG_BONUS
        context.final_stat.crit *= self.CRIT_RATE


class FlameWheelReturn(Ability):
    """炎輪回帰

    双炎ランクを獲得した際、ツインラッシュ・ラースアクス・アクススパイラルのうち残りリキャストが
    最も長いスキルのリキャストを1.5秒短縮する（基準時間で数える。装備していないものは比べない）。

    **残りには戻っている途中のチャージも数える**（ツインラッシュはチャージが1つ残っていても、2つ目のチャージの
    残りで比べる）。双炎型の3分間の実測で、チャージが残っているツインラッシュを残り0と見ると、140秒すぎの
    ツインラッシュが2回とも約1秒遅れ（2回続けて押した2回目にチャージが戻っていない）、数える形では遅れが無い。
    """
    EFFECT = "双炎ランクを獲得した際、ツインラッシュ・ラースアクス・アクススパイラルのうち残りリキャストが最も長いスキルのリキャスト-1.5秒。"

    name = "formless_flame_wheel_return"

    REDUCTION = 1.5

    def on_formless_rank_gain(self, rank, simulator):
        now = simulator.state.time
        recasts = simulator.state.recasts
        longest = None
        longest_remaining = 0.0
        for name in RANK_RECAST_SKILLS:
            skill = equipped_skill(simulator.character, name)
            if skill is None:
                continue
            remaining = max(
                recasts.displayed_remaining(skill, now),
                recasts.displayed_charge_remaining(skill, now),
            )
            if remaining > longest_remaining:
                longest, longest_remaining = skill, remaining
        if longest is not None:
            recasts.reduce(longest, self.REDUCTION, now)


class SpiritFireReturn(Ability):
    """霊火回帰

    ツインラッシュにより、失った霊火の5%を回復する。双炎ランクS段階時は、回復効果が30%に強化される（ゲーム内の説明）。

    - 「失った霊火」は発動した時点の 上限−今の量（仮）
    - ランクSの「30%に強化」は回復の割合が 5% → 30% になると読んだ
    """
    EFFECT = "ツインラッシュにより、失った霊火の5%を回復する。双炎ランクS段階時は、回復効果が30%に強化される。"

    name = "formless_spirit_fire_return"

    TRIGGER_SKILL = "twin_rush"
    RATE = 0.05
    RANK_S_RATE = 0.30

    def on_cast(self, skill, simulator):
        if skill.name != self.TRIGGER_SKILL:
            return
        energy = simulator.state.resources.get("frame_energy")
        lost = energy.maximum - energy.current
        if lost <= 0:
            return
        rate = self.RANK_S_RATE if formless_rank(simulator.state) >= RANK_S else self.RATE
        gain_frame_energy(simulator, lost * rate, skill)


# クリムゾンブロウへの派生までに数えた双炎ランクの獲得（BattleState の counter のキー）
RANK_GAINS_KEY = "_formless_rank_gains"


class CrimsonBlowDerive(Ability):
    """クリムゾンブロウ（maxroll: Soaring Flame）

    双炎ランクを6回獲得するか、バーニングギアを発動するごとに、スパイラルブロウがクリムゾンブロウに派生する。
    クリムゾンブロウを発動した後、灼炎（Blaze: 火属性ボーナス+10%・8秒）を獲得する。

    - 派生を押すのは `skills/twin_striker_formless.py` の `use_crimson_blow`
    - 獲得の数え方は `FormlessRank`（クリムゾンブロウはスパイラルブロウと同じスキル・ヒットの無いアクススパイラルも獲得）。
      バーニングギアでの派生は獲得の数を戻さない。S4双炎型の3分間の実測2つで、Soaring Flame の53回（ギア12回・獲得6回ごと41回）が
      すべて計算と0.4秒以内で合う（`scenarios/twin_striker_formless_320.py`）
    - バーニングギアでの派生は発動の終わり（`BurningGear.on_finish` が `on_burning_gear_finish` を呼ぶ）
    - 灼炎は重ならず付け直す（`refresh`）。クリムゾンブロウの1段目・2段目のどちらでも付く（S4双炎型の3分間の実測で、
      Blaze が段ごとに付き直していた。1段目だけでは2段目の約0.8秒ぶん早く切れ、アクススパイラルの1ヒットが実測より8%低い区間があった）
    """
    EFFECT = "双炎ランクを6回獲得するか、バーニングギアを発動するごとに、スパイラルブロウがクリムゾンブロウへ派生する。クリムゾンブロウの発動後、灼炎（火属性ボーナス+10%・8秒）を獲得。"

    name = "formless_crimson_blow"

    GAINS_PER_DERIVE = 6
    BLAZE_DURATION = 8

    class Blaze(Modifier):
        """灼炎: 火属性ボーナス+10%。"""

        affects_recast_speed = False
        FIRE_BONUS = 0.10

        def modify_active_final(self, context):
            context.final_stat.fire_element_bonus += self.FIRE_BONUS

    def on_formless_rank_gain(self, rank, simulator):
        gains = counter(simulator.state, RANK_GAINS_KEY)
        gains.value += 1
        if gains.value >= self.GAINS_PER_DERIVE:
            gains.value = 0
            arm_crimson_blow(simulator.state)

    def on_burning_gear_finish(self, simulator):
        # バーニングギアの派生は発動の終わり（Wasteland's End のバフと同じ時刻。S4双炎型の3分間の実測2つの12回）
        arm_crimson_blow(simulator.state)

    def on_cast(self, skill, simulator):
        if skill.name in (CRIMSON_BLOW, CRIMSON_BLOW_2):
            simulator.buff_manager.refresh(self.Blaze(), self.BLAZE_DURATION)


class EruptionBreak(Ability):
    """イラプション［破攻］（maxroll: Formless Flame Slash Attack Break）

    通常攻撃、スパイラルブロウ、クリムゾンブロウからイラプションを発動できる（ヘイグ）。
    """
    EFFECT = "通常攻撃・スパイラルブロウ・クリムゾンブロウからイラプションが発動する。"

    name = "formless_eruption_break"

    ERUPTION_SOURCES = ("blazing_swing", "spiral_blow", CRIMSON_BLOW)


class EruptionMastery(Ability):
    """イラプション［極意］（maxroll: Expertise Formless Flame Slash）

    ラースアクス・ツインラッシュ・アクススパイラルの発動からイラプションを発動できる。
    「発動から」は、ほかの発動元と同じくヒットごとの抽選としている（仮）。
    """
    EFFECT = "ラースアクス・ツインラッシュ・アクススパイラルからイラプションが発動する。"

    name = "formless_eruption_mastery"

    ERUPTION_SOURCES = ("wrath_axe", "twin_rush", "axe_spiral")


class EruptionBreakLuck(Ability):
    """イラプション・破（maxroll: Formless Flame Slash - Break）

    イラプションが幸運の一撃を発生させられるようになり、幸運の一撃倍率+5%。
    さらに幸運1%につき幸運の一撃倍率+0.8%（ゲーム内の表示。maxroll は1.2%）。

    - 倍率の加算は**どのスキルの幸運の一撃にも乗る**（ステータス画面の幸運の一撃倍率が、取ると
      68.66% → 108.42% になる。ゲーム内で確認。+5%＋幸運43.47%×0.8 と合う）
    - 幸運率は全部の効果を積んだ後の値を読む（`FinalStat.dmg_luck_per_luck`）
    """
    EFFECT = "イラプションで幸運の一撃が発生するようになり、幸運の一撃倍率+5%。さらに幸運1%につき幸運の一撃倍率+0.8%。"

    name = "formless_eruption_break_luck"

    ERUPTION_CAN_BE_LUCKY = True
    LUCK_DMG = 0.05
    LUCK_DMG_PER_LUCK = 0.8

    def modify_final(self, context):
        final = context.final_stat
        final.dmg_luck += self.LUCK_DMG
        final.dmg_luck_per_luck += self.LUCK_DMG_PER_LUCK


class EruptionLuck(Ability):
    """イラプション［幸運］（maxroll: Formless Flame Slash Luck）

    幸運の割合に応じてイラプションの1〜3段目の発動確率が上がる（幸運1%につきそれぞれ
    +0.2%/0.1%/0.05%）が、イラプションの会心確率は半減する（ヘイグ）。
    """
    EFFECT = "幸運1%につき、イラプションの1〜3段目の発動確率がそれぞれ+0.2%/+0.1%/+0.05%。ただしイラプションの会心確率は半減する。"

    name = "formless_eruption_luck"

    STAGE_BONUS_PER_LUCK = (0.2, 0.1, 0.05)
    CRIT_RATE = 0.5

    def eruption_luck_bonus(self, final_stat):
        luck = min(max(final_stat.luck, 0.0), 1.0)
        return tuple(luck * rate for rate in self.STAGE_BONUS_PER_LUCK)

    def modify_final(self, context):
        if context.skill.name == "eruption":
            context.final_stat.crit *= self.CRIT_RATE


class FormlessLuckySoul(Ability):
    """双炎・幸運（maxroll: Time Wheel Lucky Soul。対応は仮）

    説明は「双炎ランク1段階につき、幸運の一撃倍率+2%」だが、**効果を入れていない**。ランクS・炎魂5・
    双炎[連撃]3スタックのステータス画面が 197.42% で、素の 108.42%＋炎魂 8%＋連撃 81% でちょうど尽きる
    （ランクの分が残らない）。実際の効果は分からない。
    """
    EFFECT = "双炎ランク1段階につき、幸運の一撃倍率+2%（ステータス画面に現れないので、計算には入れていない）。"

    name = "formless_lucky_soul"


class FormlessStrengthSoul(Ability):
    """双炎・筋力（maxroll: Time Wheel Agile Soul）

    双炎ランク1段階につき、筋力+2.5%（ゲーム内の表示の+2.5%。maxroll は1段階1.3%。
    1段階あたりの値として読んだ）。
    """
    EFFECT = "双炎ランク1段階につき、筋力+2.5%。"

    name = "formless_strength_soul"

    STRENGTH_UP_PER_RANK = 0.025

    def modify_raw(self, context):
        context.working_stat.strength_up += (
            self.STRENGTH_UP_PER_RANK * formless_rank(context.battle_state)
        )


class FormlessBurnAttack(BurnAttack):
    """焚攻（maxroll: Burning Attack）。敵が精鋭以上で火属性ボーナス+8%（ゲーム内の表示。炎舞の焚攻と同じ）。
    対象が精鋭以上のときだけ（炎舞の焚攻が判定する）。"""
    EFFECT = "精鋭以上の対象へ攻撃する時、火属性ボーナス+8%。"

    name = "formless_burn_attack"


# 炎舞と同じ効果のもの

class FormlessMultiFlameSlash(MultiFlameSlash):
    """多重炎斬（炎舞と同じ効果。`MultiFlameSlash` が実装）"""

    name = "formless_multi_flame_slash"


class FormlessSpiritFireHarvest(SpiritFireHarvest):
    """霊火刈奪（炎舞と同じ効果。`SpiritFireHarvest` が実装）"""

    name = "formless_spirit_fire_harvest"


def _gear_active(battle_state):
    return count_active(battle_state, BurningGear.Buff) > 0


class FlameAssault(Ability):
    """火焔突撃

    バーニングギアの持続期間中、ラースアクス、アクススパイラルで幸運の一撃が発動すると、ツインラッシュの
    チャージ時間-1秒（ゲーム内の表示）。短縮は基準時間の1秒（`RecastManager.reduce`）。期待値モードでは
    幸運の一撃を確率で積んで数える（`lucky_events`）。
    """
    EFFECT = "バーニングギアの効果中、ラースアクス・アクススパイラルで幸運の一撃が発動すると、ツインラッシュのチャージ時間-1秒。"

    name = "formless_flame_assault"

    SOURCES = ("wrath_axe", "axe_spiral")
    TARGET_SKILL = "twin_rush"
    REDUCTION = 1.0

    def on_hit(self, context, result, simulator):
        if base_skill_name(context.skill) not in self.SOURCES:
            return
        if not _gear_active(simulator.state):
            return
        count = lucky_events(context, result, simulator, "_formless_flame_assault_lucky")
        if not count:
            return
        skill = equipped_skill(simulator.character, self.TARGET_SKILL)
        if skill is not None:
            simulator.state.recasts.reduce(skill, self.REDUCTION * count, simulator.state.time)


AXE_SPIRAL = "axe_spiral"
AXE_SPIRAL_HITS = "_formless_axe_spiral_hits"
AXE_SPIRAL_HITS_AT = "_formless_axe_spiral_hits_at"


def _count_axe_spiral_hit(context, simulator):
    """アクススパイラルの命中を数えて、何ヒット目かを返す（同じヒットで複数のアビリティが呼んでも1回）。"""
    hits = counter(simulator.state, AXE_SPIRAL_HITS)
    seen = state_of(simulator.state, AXE_SPIRAL_HITS_AT, lambda: [None])
    if seen[0] is not context:
        seen[0] = context
        hits.value += 1
    return int(hits.value)


def _reset_axe_spiral_hits(skill, simulator):
    if skill.name == AXE_SPIRAL:
        counter(simulator.state, AXE_SPIRAL_HITS).value = 0


def _is_spin_start(hit):
    """回転（2ヒット）の1ヒット目か。"""
    return hit % 2 == 1


class DoubleInferno(Ability):
    """二重烈焔

    アクススパイラルがメイン対象に鬼火を3スタック付加する。双炎ランクS段階時、アクススパイラルが
    対象に命中すると10秒間持続する狂炎を1スタック付加し、12スタックまで累積されるとフレアバーストを
    発動して狂炎スタック数をクリアする（ゲーム内の表示）。

    鬼火は**2ヒット（1回転）につき3スタック**（実測）。回転の1ヒット目で付けた（仮）。狂炎は命中ごと（仮）。
    """
    EFFECT = "アクススパイラルがメイン対象に鬼火を3スタック付与する。双炎ランクSのとき、アクススパイラルの命中で狂炎（10秒）を1スタック付与し、12スタックでフレアバーストが発動して狂炎がリセットされる。"

    name = "formless_double_inferno"

    TARGET_SKILL = AXE_SPIRAL
    ONI_BI_STACKS = 3

    def on_cast(self, skill, simulator):
        _reset_axe_spiral_hits(skill, simulator)

    def on_hit(self, context, result, simulator):
        if context.skill.name != self.TARGET_SKILL:
            return
        if _is_spin_start(_count_axe_spiral_hit(context, simulator)):
            apply_oni_bi(simulator, self.ONI_BI_STACKS)
        if formless_rank(simulator.state) >= RANK_S:
            add_kyouen(simulator, 1)


class FlareBurstInferno(Ability):
    """フレアバースト[烈焔]

    ターゲットに鬼火が付与されたとき、30%の固定確率で持続10秒の狂炎を1スタック蓄積する。狂炎が12スタックに
    達するとフレアバーストが発動し、狂炎のスタック数がリセットされる（ゲーム内の表示）。

    抽選は付いた鬼火1スタックごと（仮。1分間の実測のフレアバーストの回数に合わせた）。
    """
    EFFECT = "対象に鬼火が付与されたとき、30%の固定確率で狂炎（10秒）を1スタック蓄積。12スタックでフレアバーストが発動し、狂炎がリセットされる。"

    name = "formless_flare_burst_inferno"

    CHANCE = 0.30

    def on_oni_bi_applied(self, simulator, stacks):
        for _ in range(stacks):
            if roll_chance(simulator, self.CHANCE, simulator.state, "formless_flare_burst_inferno"):
                add_kyouen(simulator, 1)


class Inferno(Ability):
    """烈焔

    熾炎状態のとき、マスタリースキルがメイン対象に命中すると鬼火を付与する（ゲーム内の表示）。
    熾炎＝クリムゾンブロウの後の灼炎（maxroll の「Blaze の間」）。

    付く数は1ヒットにつき1つ。S4双炎型の3分間の実測で、アクススパイラルの341ヒットのうち268ヒットで同じ時刻に
    鬼火の追加のダメージ（上限のときに付けた分）が出ていて、2ヒット（1回転）につき1つでは足りない（計算は311ヒット中
    113）。S3 の実測では1回転につき1つだった。ツインラッシュ・ラースアクスは S3・S4 とも1ヒットにつき1つ。
    ほかのマスタリースキルも1ヒットにつき1つとした（仮）。
    """
    EFFECT = "熾炎状態のとき、マスタリースキルがメイン対象に命中すると鬼火を付与する。"

    name = "formless_inferno"

    def on_hit(self, context, result, simulator):
        skill = context.skill
        if skill.skill_type != "mastery":
            return
        if count_active(simulator.state, CrimsonBlowDerive.Blaze):
            apply_oni_bi(simulator, 1)


class JakumetsuHellfire(Ability):
    """寂滅の業火: バーニングギアの持続期間中、マスタリースキルダメージ+30%（ゲーム内の表示）。

    共通アビリティの「マスタースキルのダメージ+5%」と同じ `skill_dmg_bonus`。
    """
    EFFECT = "バーニングギアの効果中、マスタリースキルのダメージ+30%。"

    name = "formless_jakumetsu_hellfire"

    DAMAGE_UP = 0.30

    def modify_final(self, context):
        if context.skill.skill_type == "mastery" and _gear_active(context.battle_state):
            context.final_stat.skill_dmg_bonus += self.DAMAGE_UP


class SupremeBattlefield(Ability):
    """無上の戦域: 器用さ1%につき火属性ボーナス+0.26%（S4 の日本版のアップデート予告。S3 は+0.2%）。"""
    EFFECT = "器用さ1%につき、火属性ボーナス+0.26%。"

    name = "formless_supreme_battlefield"

    FIRE_BONUS_PER_MASTERY = 0.26

    def modify_final(self, context):
        context.final_stat.fire_element_bonus += self.FIRE_BONUS_PER_MASTERY * context.final_stat.mastery


class _GearExtension:
    def __init__(self):
        self.extended = 0.0


class BurnAcceleration(Ability):
    """燃焼加速

    双炎ランク獲得時、バーニングギアの残りのリキャスト-0.5秒、またはその持続時間+0.5秒
    （延長時間は累計で5秒まで）（ゲーム内の表示）。

    S4双炎型の3分間の実測に合わせて、**リキャストはいつも縮め、効果中なら持続時間も延ばす**（両方）。
    バーニングギアのバフは毎回20.5秒（15秒＋5.5秒）続き、発動の間隔は31〜34秒だった。「効果中なら延ばし、
    そうでなければ縮める」と読むと発動の間隔が実測より長くなる。延長は累計が5秒を超えるまで0.5秒ずつ足すので、
    最後の1回で5.5秒になる（実測の20.5秒——発動の終わりから——と合わせた。仮。以前は5.0秒で止まっていた）。
    """
    EFFECT = "双炎ランクの獲得時、バーニングギアの残りリキャスト-0.5秒、または効果時間+0.5秒（延長は累計5秒まで）。"

    name = "formless_burn_acceleration"

    TARGET_SKILL = "burning_gear"
    STEP = 0.5
    MAX_EXTENSION = 5.0

    @staticmethod
    def _state(battle_state):
        return state_of(battle_state, "_formless_burn_acceleration", _GearExtension)

    def on_cast(self, skill, simulator):
        if skill.name == self.TARGET_SKILL:
            self._state(simulator.state).extended = 0.0

    def on_formless_rank_gain(self, rank, simulator):
        battle_state = simulator.state
        now = battle_state.time
        state = self._state(battle_state)
        active = next(
            (a for a in battle_state.active_modifiers if isinstance(a.modifier, BurningGear.Buff)),
            None,
        )
        if active is not None and state.extended < self.MAX_EXTENSION + 1e-9:
            state.extended += self.STEP
            # 同じインスタンスで付け直す（ランクの違うバーニングギアの値を保つ）
            simulator.buff_manager.refresh(active.modifier, active.expire_time - now + self.STEP)
        skill = equipped_skill(simulator.character, self.TARGET_SKILL)
        if skill is not None:
            battle_state.recasts.reduce(skill, self.STEP, now)


class LuckyBlade(Ability):
    """幸運の連刃: マスタリースキルとイラプションが対象の物理防御力を35%無視する
    （S4 の日本版のアップデート予告。S3 はマスタリースキルだけ）。"""
    EFFECT = "マスタリースキルとイラプションが対象の物理防御力を35%無視する。"

    name = "formless_lucky_blade"

    DEFENSE_IGNORE = 0.35

    def modify_final(self, context):
        if context.skill.skill_type == "mastery" or context.skill.name == "eruption":
            context.final_stat.defense_ignore += self.DEFENSE_IGNORE


class EndingFlame(Ability):
    """終焉の焔: 究極スキルを発動した後、15秒間、25%の火属性ボーナスを獲得する（ゲーム内の表示）。"""
    EFFECT = "究極スキルの発動後15秒間、火属性ボーナス+25%。"

    name = "formless_ending_flame"

    DURATION = 15

    class Buff(Modifier):
        affects_recast_speed = False
        FIRE_BONUS = 0.25

        def modify_active_final(self, context):
            context.final_stat.fire_element_bonus += self.FIRE_BONUS

    def on_cast(self, skill, simulator):
        if skill.skill_type == "ultimate":
            simulator.buff_manager.refresh(self.Buff(), self.DURATION)


class HellfireMeteor(Ability):
    """流星火

    双炎ランクS段階時、ラースアクスを発動するたびメイン対象の位置に流星火（攻撃力の500%）を1つ召喚する
    （ゲーム内の表示）。

    1段につき1つ（`METEORS_PER_STAGE`）。S4双炎型の3分間の実測で、ラースアクスの段の発動77回に対して流星火が77回で、
    どの段も直後に1つずつ出ていた。S3 の実測（1段ずつゆっくり回す）では3・4段目が2つずつ出ていて、続けて放つと
    1つになることがあった。
    """
    EFFECT = "双炎ランクSのとき、ラースアクスを発動するたびメイン対象の位置に流星火（攻撃力の500%）を召喚する。"

    name = "formless_hellfire_meteor"

    METEORS_PER_STAGE = (1, 1, 1, 1)

    def on_cast(self, skill, simulator):
        if base_skill_name(skill) != "wrath_axe":
            return
        if formless_rank(simulator.state) >= RANK_S:
            for _ in range(self.METEORS_PER_STAGE[getattr(skill, "STAGE", 0)]):
                summon_meteor(simulator)


class FlareBurstLuck(Ability):
    """フレアバースト[幸運]

    鬼火で幸運の一撃が発生可能になる。対象のその時点の鬼火スタック数に応じてフレアバーストのダメージが
    アップする（鬼火1スタックにつき+5%）（ゲーム内の表示）。「ダメージ+」は `skill_dmg_bonus`（仮）。
    """
    EFFECT = "鬼火で幸運の一撃が発生するようになる。対象の鬼火1スタックにつき、フレアバーストのダメージ+5%。"

    name = "formless_flare_burst_luck"

    ONI_BI_CAN_BE_LUCKY = True
    FLARE_BURST_DMG_PER_ONI_BI = 0.05


class EruptionFlame(Ability):
    """イラプション・焔: イラプションが5%の火属性ボーナスを獲得する（ゲーム内の表示）。"""
    EFFECT = "イラプションの火属性ボーナス+5%。"

    name = "formless_eruption_flame"

    FIRE_BONUS = 0.05

    def modify_final(self, context):
        if context.skill.name == "eruption":
            context.final_stat.fire_element_bonus += self.FIRE_BONUS


class FormlessCombo(Ability):
    """双炎[連撃]

    マスタリースキルがメイン対象に5回ダメージを与えるごとにバフを1スタック獲得し、以後の8秒間、
    幸運の一撃の倍率+27%、さらに幸運の一撃の会心率-20%。3スタックまで（ゲーム内の表示）。

    - タイマーはスタック全体で1つで、スタックが付くたびに（上限でも）8秒へ戻る（ゲームの仕様）
    - 「幸運の一撃の会心率-20%」は、幸運の一撃の部分（表示の 幸運/会心幸運）の会心率だけを下げる
      （`FinalStat.lucky_crit`）。ヒット本体の会心率は変わらない。実測（会心率7.91%）: ゲームの総ヒット数は
      幸運の一撃も1件と数え、取らないと会心幸運は幸運466件中34件（7.3%）、取ると1089件中1件。会心の件数は
      取っても総ヒット数から幸運の件数を引いた本体の 355/4326＝8.2% でステータスどおり。-20%がスタックごとかは
      会心率が低くて見分けられないのでスタックごととした（仮）
    """
    EFFECT = "マスタリースキルがメイン対象に5回ダメージを与えるごとにバフを1スタック獲得（8秒・最大3スタック）: 幸運の一撃倍率+27%、幸運の一撃の会心確率-20%。"

    name = "formless_combo"

    HITS_PER_STACK = 5
    DURATION = 8
    MAX_STACKS = 3

    class Stack(Modifier):
        affects_recast_speed = False
        LUCK_DMG = 0.27
        LUCKY_CRIT = -0.20

        def __init__(self, stacks=1):
            self.stacks = stacks

        def modify_active_final(self, context):
            context.final_stat.dmg_luck += self.LUCK_DMG * self.stacks
            context.final_stat.lucky_crit += self.LUCKY_CRIT * self.stacks

    def on_hit(self, context, result, simulator):
        if context.skill.skill_type != "mastery":
            return
        hits = counter(simulator.state, "_formless_combo_hits")
        hits.value += 1
        if hits.value < self.HITS_PER_STACK:
            return
        hits.value = 0
        add_stacks(simulator, self.Stack, self.Stack, 1, self.MAX_STACKS, self.DURATION)


class EruptionCombo(Ability):
    """イラプション[連撃]: 双炎ランク1段階につき、イラプションのダメージ+2%（ゲーム内の表示）。"""
    EFFECT = "双炎ランク1段階につき、イラプションのダメージ+2%。"

    name = "formless_eruption_combo"

    DAMAGE_PER_RANK = 0.02

    def modify_final(self, context):
        if context.skill.name == "eruption":
            context.final_stat.skill_dmg_bonus += self.DAMAGE_PER_RANK * formless_rank(context.battle_state)


class EruptionLucky(Ability):
    """イラプション・幸: イラプションの幸運確率+8%（ゲーム内の表示）。"""
    EFFECT = "イラプションの幸運確率+8%。"

    name = "formless_eruption_lucky"

    LUCK = 0.08

    def modify_final(self, context):
        if context.skill.name == "eruption":
            context.final_stat.luck += self.LUCK


class Starfire(Ability):
    """星火: マスタリースキルでダメージを与えると、その後10秒間、火属性攻撃力+22。最大10スタック（ゲーム内の表示）。

    ヒットごとに1スタック。タイマーはスタック全体で1つで、付くたびに（上限でも）10秒へ戻る（ゲームの仕様）。
    """
    EFFECT = "マスタリースキルでダメージを与えると、その後10秒間、火属性攻撃力+22（最大10スタック）。"

    name = "formless_starfire"

    DURATION = 10
    MAX_STACKS = 10

    class Stack(Modifier):
        affects_recast_speed = False
        FIRE_ATK = 22

        def __init__(self, stacks=1):
            self.stacks = stacks

        def modify_active_raw(self, context):
            context.working_stat.atk_fire_element += self.FIRE_ATK * self.stacks

    def on_hit(self, context, result, simulator):
        if context.skill.skill_type != "mastery":
            return
        add_stacks(simulator, self.Stack, self.Stack, 1, self.MAX_STACKS, self.DURATION)
