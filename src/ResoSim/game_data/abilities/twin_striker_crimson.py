"""炎舞（Twin Striker Crimson）アビリティツリーの名前付きノードが持つアビリティ。

数値だけのノード（耐久力+30／筋力+10／火属性攻撃力+5）は StatNodeAbility が受け持つので、
ここにあるのは固有名を持つ29個だけ。

**未実装として残してあるのは2つだけ**（多重炎斬＝複数ターゲットのモデルが無い、
霊火刈奪＝撃破のモデルが無い）。理由は各クラスの docstring にある。

**可変状態を Ability インスタンスに持たせないこと**。アビリティノードはモジュール
レベルのシングルトンとして定義され、同じインスタンスがそのまま Character に積まれるため、
プロセス内で複数の Simulator を作ると状態が漏れる。カウンタ類は BattleState へ
動的属性として遅延生成で持たせる（game_data/battle_helpers.py）。
"""

from game_data.abilities.ability import Ability
from game_data.battle_helpers import (
    add_stacks,
    alive_targets,
    counter,
    crimson_boiling,
    crimson_gauge_percent,
    equipped_skill,
    factor_product,
    progress,
    resource,
    resource_percent,
    snapshot,
    target_is_elite,
    target_state,
)
from game_data.skills.skill_grades import derived_class
from game_data.skills.twin_striker_crimson import (
    CrimsonImpact,
    Eruption,
    FinalStrike,
    FlameSpin,
    Ignition,
    grant_free_burning_cross,
    ignition_active,
    in_flame_area,
    try_trigger_flame_spin,
)
from game_data.skills.twin_striker_common import gain_frame_energy
from model.modifier import Modifier
from model.plain_sum import plain_sum


# 「クロス／ラーヴァ／クリムゾン」の3種（炎舞連撃・墜炎の宿命が対象にする）
COMBO_TARGET_SKILLS = ("burning_cross", "lava_impact", "crimson_impact")


def _hp_fraction(battle_state, fraction):
    """最大HPの fraction 倍。炎舞ゲージは内部値がHPと同スケールなので共用できる。

    リソースがまだ登録されていない瞬間（BattleState.from_character の初回計算）は 0。
    """
    hp = resource(battle_state, "hp")
    return 0.0 if hp is None else hp.maximum * fraction


class BurningCharge(Ability):
    """バーニングチャージ

    ブレイズアクス命中時、15%の固定確率でバーニングクロスを+1スタック、
    かつ次の発動は霊火消費なし。

    「+1スタック」はリキャストを進めずチャージだけを返す（RecastManager.grant_charge）。
    「霊火消費なし」は BattleState のフラグで、BurningCross.costs_for が読んで
    on_use で消す。

    **抽選は当たった敵ごと**で、当たった敵ごとに+1スタック（S4炎舞3分5体の実測: アクス35回×3体で、霊火0のクロスのバフ
    Instant Flowing Splendor が15件＝35×3×15%＝15.75件。うち2回は1回のアクスで2件。アクスごとの抽選なら5.25件）。
    """
    EFFECT = "ブレイズアクスの命中時、15%の固定確率でバーニングクロスのスタック+1、かつ次のバーニングクロスは霊火を消費しない。"

    name = "crimson_burning_charge"

    SOURCE_SKILL = "blaze_axe"
    CHANCE = 0.15

    def on_hit(self, context, result, simulator):
        if context.skill.name != self.SOURCE_SKILL:
            return

        # 装備済みインスタンスを渡す（クラスを渡すと RecastManager がそれを保持し、
        # リキャスト速度の算出で gather_modifiers にクラスが混ざってしまう）。
        target = equipped_skill(simulator.character, "burning_cross")
        if target is None:
            return

        # 期待値モードでは抽選せず確率そのものを積む（発動回数を seed に依存させない）。
        # FlameDanceUltimate と同じ形で、端数は戦闘の終わりに落ちる。
        count = counter(context.battle_state, "_crimson_burning_charge")
        reached = alive_targets(context.battle_state, context.skill, context.attack)
        if simulator.accumulate_events:
            count.value += self.CHANCE * reached
        else:
            rng = simulator.random("crimson_burning_charge")
            count.value += sum(1 for _ in range(reached) if rng.random() < self.CHANCE)
        while count.value >= 1:
            count.value -= 1
            simulator.state.recasts.grant_charge(target, simulator.state.time)
            grant_free_burning_cross(simulator.state)


class FlameArmorBreak(Ability):
    """炎舞破甲

    会心ダメージを与えると、対象の物理防御力を22%無視。

    持続時間の指定が無いので、**会心の一撃そのものが22%無視する**と解釈している
    （DamageCalculator は会心の成否を知っているので、率を渡すだけでよい）。
    """
    EFFECT = "会心ダメージを与えると、対象の物理防御力を22%無視する。"

    name = "crimson_flame_armor_break"

    DEFENSE_IGNORE = 0.22

    def modify_final(self, context):
        context.final_stat.defense_ignore_crit += self.DEFENSE_IGNORE


class MultiFlameSlash(Ability):
    """多重炎斬

    マスタースキルが命中したターゲット1体につきダメージ+10%、最大+60%。**単体でも+10%**（効果文は「1体増えるごとに」だが、
    クロスの実測は単体で多重炎斬なし 47.50k・あり 50.90k、4体に当てて 130.60k（会心）、5体に当てて 137.88k（会心）で、当たった体数×10%に0.03%以内で合う）。
    当たる敵は生きている敵のうちスキルの届く範囲（`Skill.max_targets`）。最大5体なので実際の上限は+50%。
    体数は攻撃を解決する時点の生きている敵の数。
    """
    EFFECT = "マスタリースキルが命中した対象1体につき、ダメージ+10%（最大+60%）。"

    name = "crimson_multi_flame_slash"

    PER_TARGET = 0.10
    MAX_BONUS = 0.60

    def modify_final(self, context):
        if context.skill.skill_type != "mastery":
            return
        targets = alive_targets(context.battle_state, context.skill, context.attack)
        context.final_stat.skill_dmg_bonus += min(self.MAX_BONUS, self.PER_TARGET * targets)


class FlameBreakingSlash(Ability):
    """炎舞破斬

    会心ダメージ+8%。
    """
    EFFECT = "会心ダメージ+8%。"

    name = "crimson_flame_breaking_slash"

    DMG_CRIT = 0.08

    def modify_final(self, context):
        context.final_stat.dmg_crit += self.DMG_CRIT


class RagingFlameEdge2(Ability):
    """怒炎狂鋭・二

    ファスト1%につき、マスタリースキルのリキャスト加速+0.5%。

    リキャスト速度は RecastManager が毎時刻引くので、進行中のリキャストにも遡って効く。
    """
    EFFECT = "ファスト1%につき、マスタリースキルのリキャスト加速+0.5%。"

    name = "crimson_raging_flame_edge_2"

    RECAST_SPEED_PER_FAST = 0.5

    def modify_final(self, context):
        if context.skill.skill_type != "mastery":
            return
        context.final_stat.recast_speed += (
            context.final_stat.fast * self.RECAST_SPEED_PER_FAST
        )


class SoulFlame(Ability):
    """魂焔: ゲージ20%/50%/80%に届くと攻撃力+2%ずつ。熱き戦意中は効果2倍。

    **仮**: 届いた段の数だけ常に乗る（ゲージが段より下がれば外れる。持続時間は書かれていない）。
    """
    EFFECT = "炎舞ゲージが20%/50%/80%に届くと、攻撃力+2%ずつ。熱き戦意中は効果2倍。"

    name = "crimson_soul_flame"

    THRESHOLDS = (20, 50, 80)
    ATK_UP = 0.02

    def modify_raw(self, context):
        battle_state = context.battle_state
        gauge = crimson_gauge_percent(battle_state)
        stacks = sum(1 for threshold in self.THRESHOLDS if gauge >= threshold - 1e-9)
        if not stacks:
            return
        scale = 2 if crimson_boiling(battle_state) else 1
        context.working_stat.atk_up += self.ATK_UP * stacks * scale


class FlameSecretArt(Ability):
    """火焔奥義: イグニッション中、ラッシュがメイン対象に10ヒットするごとにイグニッションの持続+0.5秒（最大+5秒）。

    **仮**: 延長はイグニッション1回ごとに最大+5秒。

    ゲーム内の説明には無いが、**以前の効果（ゲージ15%ごとにイグニッションのリキャスト短縮）も残っている**
    （`on_resource_gain`）。S4炎舞3分320紫の実測で、イグニッションがバーニングギア（同じリキャスト45秒・同じ加速）より
    周ごとに 0.7/1.5/1.5/0秒 縮んでいた（実測）。この形の計算は 1.34/1.52/1.45/0.33秒（16本平均）で、
    縮まない周は熱き戦意（ゲージが回復しない）の周。15% はゲージの上限（攻撃力×100）で数える。

    短縮は「ファスト10%につき追加で-0.1秒」（率そのまま。fast=0.30 なら追加で-0.3秒）で、基準時間で数えるので
    リキャスト速度による割り増しは受けない（録画で「ゲージ15%獲得で1秒短縮」を確認）。
    **1回のゲージ回復につき短縮は1回まで**（クリムゾンインパクト1ヒットでゲージが30%→100%になっても約1秒）。
    **15%に届いたら累計を0に戻し、超えた分は持ち越さない**（持ち越す形では、1分間のイグニッションの使用が実測より早かった）。
    """
    EFFECT = (
        "イグニッション中、バーニングラッシュがメイン対象に10回命中するごとにイグニッションの効果時間+0.5秒（最大+5秒）。"
        "（説明には無いが、炎舞ゲージを15%チャージするたびイグニッションの残りリキャスト-0.5秒、ファスト10%につき追加で-0.1秒。1回につき最大-1秒）"
    )

    name = "crimson_flame_secret_art"

    HITS = 10
    EXTENSION = 0.5
    MAX_EXTENSION = 5.0

    def on_hit(self, context, result, simulator):
        if context.skill.name != "burning_rush":
            return
        for active in simulator.state.active_modifiers:
            buff = active.modifier
            if not isinstance(buff, Ignition.Buff):
                continue
            # 延長の数はバフのインスタンスに持つ（イグニッションを使うたびに新しいバフになる）
            hits = getattr(buff, "_rush_hits", 0.0) + context.skill.damage_weight
            extended = getattr(buff, "_extended", 0.0)
            added = 0.0
            while hits >= self.HITS and extended + added < self.MAX_EXTENSION - 1e-9:
                hits -= self.HITS
                added += self.EXTENSION
            buff._rush_hits = hits
            if added:
                buff._extended = extended + added
                remaining = active.expire_time - simulator.state.time
                simulator.buff_manager.refresh(buff, remaining + added)
            return

    # ゲージの上限の15%ごとの短縮（超えた分は持ち越さない）
    CHARGE_FRACTION = 0.15
    BASE_REDUCTION = 0.5
    MAX_REDUCTION = 1.0

    def on_resource_gain(self, name, gained, simulator):
        if name != "crimson_gauge" or gained <= 0:
            return
        gauge = resource(simulator.state, "crimson_gauge")
        if gauge is None:
            return
        charge = progress(simulator.state, "_crimson_flame_secret_art")
        if not charge.take(gained, gauge.maximum * self.CHARGE_FRACTION):
            return
        charge.value = 0.0   # 超えた分は持ち越さない
        target = equipped_skill(simulator.character, "ignition")
        if target is None:
            return
        reduction = min(self.MAX_REDUCTION, self.BASE_REDUCTION + simulator.final_stat(target).fast)
        simulator.state.recasts.reduce(target, reduction, simulator.state.time)


class RagingFlameEdge1Stack(Modifier):
    """怒炎狂鋭・一のバフ（1スタックにつき会心確率+2.5%。タイマーはスタック全体で1つ）。

    会心確率+2.5%は**会心率に掛かる**（`FinalStat.crit_up`。足すのではない）。S4炎舞3分320紫の実測: 戦闘終了時
    （ムークボスの会心アップ中・このバフ3スタック）のステータスが 会心 38.71% ＝ AttrCritAdd 36.01% × (1 + AttrCritPer 7.5%)。
    時間帯ごとの会心の出た割合も、足す形ではバフの無い時間帯で 計算27.4%・実測22.1% と高く、掛ける形で 21.4% になる。
    """

    affects_recast_speed = False

    CRIT = 0.025

    def __init__(self, stacks=1):
        self.stacks = stacks

    def modify_active_final(self, context):
        context.final_stat.crit_up += self.CRIT * self.stacks


class RagingFlameEdge1(Ability):
    """怒炎狂鋭・一: 最大HPの10%を失うごとに、ただちにバフを1スタック獲得（炎舞ゲージの減少は数えない）。
    バフ：会心確率+2.5%（会心率に掛かる）、5秒持続、最大3スタック。
    """
    EFFECT = "最大HPを10%失うごとに、ただちにバフを1スタック獲得（会心確率+2.5%（会心率に掛かる）・5秒・最大3スタック。炎舞ゲージの減少は数えない）。"

    name = "crimson_raging_flame_edge_1"

    LOSS_FRACTION = 0.10
    DURATION = 5
    CAP = 3
    WATCHED = ("hp",)
    STACK = RagingFlameEdge1Stack

    def on_resource_spend(self, name, spent, simulator):
        if name not in self.WATCHED or spent <= 0:
            return
        step = _hp_fraction(simulator.state, self.LOSS_FRACTION)
        count = progress(
            simulator.state, "_crimson_raging_flame_edge_1"
        ).take(spent, step)
        add_stacks(simulator, self.STACK, self.STACK, count, self.CAP, self.DURATION)


class EndingFlameBuff(Modifier):
    """終焉の焔のバフ（火属性ボーナス+25%）。"""

    FIRE_ELEMENT_BONUS = 0.25

    def modify_active_final(self, context):
        context.final_stat.fire_element_bonus += self.FIRE_ELEMENT_BONUS


class EndingFlame(Ability):
    """終焉の焔

    ULT発動後15秒間、火属性ボーナス+25%。
    ULT ＝ 究極スキル（skill_type="ultimate"。現状はヴォルテクスインパクト）。
    """
    EFFECT = "究極スキルの発動後15秒間、火属性ボーナス+25%。"

    name = "crimson_ending_flame"

    DURATION = 15

    def on_cast(self, skill, simulator):
        if skill.skill_type != "ultimate":
            return
        simulator.buff_manager.add(EndingFlameBuff(), self.DURATION)


class FlameContract(Ability):
    """炎の契約

    イグニッション中、炎舞回復効果2倍、炎舞ゲージの最終コスト半減。

    「回復効果2倍」は回復効果（crimson_gauge_up）のバケットへ+100%。
    「最終コスト半減」は BurningRush._pay が読む倍率（炎舞ゲージの支払いにだけ掛かる）。いまのゲーム内の説明には無く、
    バーニングラッシュも炎舞ゲージを払わないので何も変わらない。
    """
    EFFECT = "イグニッション中、炎舞回復効果が2倍。"

    name = "crimson_flame_contract"

    GAUGE_UP = 1.0
    COST_RATE = 0.5

    def modify_raw(self, context):
        if ignition_active(context.battle_state):
            context.working_stat.crimson_gauge_up += self.GAUGE_UP

    def modify_final(self, context):
        if ignition_active(context.battle_state):
            context.final_stat.crimson_gauge_cost_rate *= self.COST_RATE


class FallingFlameDanceFirst(Ability):
    """墜炎ノ舞・初式

    ラーヴァインパクトを2回発動するごとに、クリムゾンインパクトへ派生。

    「派生」は、ラーヴァインパクトを2回使うと**ボタンがクリムゾンインパクトに変わり、
    それを自分で押す**形（実際のローテーション「…ラーヴァ → ラッシュ → … → クリムゾン」）。
    クリムゾンインパクトはラーヴァのリキャストを消費せず（ラーヴァのリキャストは
    そのまま進む）、ラーヴァ自身の攻撃も出ない。押すのは `use_crimson_impact(simulator)`
    （ローテーションからは `Call(use_crimson_impact)`）。
    """
    EFFECT = "ラーヴァインパクトを2回発動するごとに、クリムゾンインパクトへ派生する。"

    name = "crimson_falling_flame_dance_first"

    SOURCE_SKILL = "lava_impact"
    USES_PER_DERIVE = 2

    def on_cast(self, skill, simulator):
        # Hit 単位ではなく「発動」単位で数えるので on_hit ではなく on_cast を使う。
        if skill.name != self.SOURCE_SKILL:
            return
        count = counter(simulator.state, "_crimson_lava_uses")
        count.value = min(count.value + 1, self.USES_PER_DERIVE)


def crimson_impact_ready(battle_state):
    """クリムゾンインパクトへ派生済み（押せる）か。"""
    return (
        counter(battle_state, "_crimson_lava_uses").value
        >= FallingFlameDanceFirst.USES_PER_DERIVE
    )


def use_crimson_impact(simulator):
    """派生したクリムゾンインパクトを押す。押せなければ何もせず False。

    派生スキルなので `Simulator.trigger_skill`（リキャスト/コストを迂回）で撃ち、
    発動時間（発動→次のスキルを使えるまで）が明けるまで次の操作を待たせる。
    プレイヤーがボタンを押す操作なので、ラッシュを継続中なら他のスキルと同じく中止する
    （`trigger_skill` は発動効果用で、継続を止めない）。
    """
    state = simulator.state
    if not crimson_impact_ready(state):
        return False
    if state.activity is not None:
        simulator.activity_manager.cancel(simulator, "other_skill")
    counter(state, "_crimson_lava_uses").value = 0
    skill = derived_class(simulator.character, CrimsonImpact)()
    timing = simulator.timing.for_skill(simulator, skill)
    state.busy_until = max(state.busy_until, state.time + timing.activation_time)
    if simulator.debug_log is not None:
        simulator.debug_log.log_derived_press(state.time, skill, state.time + timing.activation_time)
    state.last_pressed = skill   # 押して出す手（ブレイズスイングの段が1段目に戻る）
    simulator.trigger_skill(skill)
    return True


class CrimsonImpactCombo(Ability):
    """クリムゾンインパクト［連撃］

    クリムゾンインパクトを3連撃のコンボ形態へ強化。
    炎舞ゲージ1%につきクリムゾンインパクトのダメージ+1%。

    3連撃化は CrimsonImpact.attacks_for がこのアビリティの有無を見て切り替える
    （連撃時の倍率が仕様に無いので、1ヒットあたりは据え置きでヒット数だけ増える）。
    """
    EFFECT = "クリムゾンインパクトを3連撃のコンボ形態へ強化。炎舞ゲージ1%につき、クリムゾンインパクトのダメージ+1%。"

    name = "crimson_impact_combo"

    TARGET_SKILL = "crimson_impact"
    DAMAGE_PER_PERCENT = 0.01

    def modify_final(self, context):
        if context.skill.name != self.TARGET_SKILL:
            return
        gauge = crimson_gauge_percent(context.battle_state)
        context.final_stat.skill_dmg_bonus += gauge * self.DAMAGE_PER_PERCENT


class FlameAreaHaste(Ability):
    """炎舞エリア・迅速

    炎舞エリア内では、攻撃速度1%につき炎舞回復効果+1%。

    攻撃速度は変換後（FinalStat）でしか分からないので modify_final に書く。
    炎舞ゲージの変換率は畳み込まずに FinalStat に載っているので、ここで足しても効く。
    見る攻撃速度は炎舞［集中］と同じく**スキル種別に依らない分**
    （FinalStat.general_attack_speed）。仮——炎舞［集中］は実測で確認済みで、
    同じ理屈の可能性が高いという判断。
    """
    EFFECT = "炎舞エリア内では、攻撃速度1%につき炎舞回復効果+1%。"

    name = "crimson_flame_area_haste"

    GAUGE_UP_PER_SPEED = 1.0

    def modify_final(self, context):
        if not in_flame_area(context.battle_state):
            return
        # 攻撃速度は全部の効果を積んだ後の値で（炎舞［集中］と同じ。`FinalStat.general_attack_speed_to`）
        context.final_stat.general_attack_speed_to.append(("crimson_gauge_up", 0.0, self.GAUGE_UP_PER_SPEED))


class FlameFocus(Ability):
    """炎舞［集中］

    攻撃速度が30%を超えた部分1%につき、マスタリースキルダメージ+0.2%。

    見る攻撃速度は**スキル種別に依らない分**（FinalStat.general_attack_speed。
    ステータス画面の値で、エメラルドホーンのファスト+13%は入る）。炎魂の
    「マスタースキル攻撃速度+5%」や炎舞加速の「バーニングラッシュの攻撃速度+20%」は
    入らない——炎魂5のクロス（対象HP10%）とバーニングラッシュの実測が、どちらも
    この形で0.03%以内に合う。modify_final の順序にも依存しなくなる。

    読むのは**「最も高い率に+X」を足した後**の攻撃速度（`FinalStat.general_attack_speed_to` で StatCalculator が
    最後に足す）。ステータスハーモニーの行き先がファストのとき、その分の攻撃速度（×(0.6＋1.0)）も入る——S4炎舞3分320金の
    実測で、行き先がファストの間だけラッシュが計算より一律 0.73%（3スタック）高く、足りない攻撃速度がちょうど
    1.6×スタックの率だった（イラプションはマスタリースキルでないので変わらない）。
    """
    EFFECT = "攻撃速度が30%を超えた部分1%につき、マスタリースキルのダメージ+0.2%。"

    name = "crimson_flame_focus"

    THRESHOLD = 0.30
    DAMAGE_PER_SPEED = 0.2

    def modify_final(self, context):
        if context.skill.skill_type != "mastery":
            return
        # 攻撃速度は全部の効果を積んだ後の値で読む（`FinalStat.general_attack_speed_to`。StatCalculator が足す）
        context.final_stat.general_attack_speed_to.append(("skill_dmg_bonus", self.THRESHOLD, self.DAMAGE_PER_SPEED))


class CrossRushBuff(Modifier):
    """クロスラッシュのバフ（バーニングラッシュダメージ+50%）。ラッシュから派生する最後の一撃にも乗る（実測）。"""

    affects_recast_speed = False

    TARGET_SKILLS = ("burning_rush", "final_strike")
    DAMAGE_UP = 0.50

    def modify_active_final(self, context):
        if context.skill.name in self.TARGET_SKILLS:
            context.final_stat.skill_dmg_bonus += self.DAMAGE_UP


class CrossRush(Ability):
    """クロスラッシュ

    バーニングクロス発動後の5秒間、バーニングラッシュダメージ+50%。
    バーニングクロスのチャージ+1。

    バフが付くのは使用の時点ではなく**1ヒット目**（S4炎舞の実測5件のクロス約120回で、HP吸収のバフと同じ時刻）。

    チャージ+1は戦闘中に変化しないので、戦闘開始時に1度だけ RecastManager へ登録する。
    """
    EFFECT = "バーニングクロスの発動後5秒間、バーニングラッシュのダメージ+50%。バーニングクロスの最大チャージ+1。"

    name = "crimson_cross_rush"

    SOURCE_SKILL = "burning_cross"
    DURATION = 5
    CHARGE_BONUS = 1

    def on_battle_start(self, simulator):
        # 装備しているインスタンスを渡す（RecastManager は型で数えるので、S4 のサブクラスにも効くように）
        cross = equipped_skill(simulator.character, self.SOURCE_SKILL)
        if cross is not None:
            simulator.state.recasts.set_max_charge_bonus(cross, self.CHARGE_BONUS)

    def on_hit(self, context, result, simulator):
        skill = context.skill
        if skill.name != self.SOURCE_SKILL or context.attack is not skill.attacks[0]:
            return
        # 重ならない（効果時間の更新）。クロスはこのアビリティで2チャージになるので5秒以内に2回撃てる
        simulator.buff_manager.refresh(CrossRushBuff(), self.DURATION)


class BurnAttack(Ability):
    """焚攻

    精鋭以上へ攻撃する時、火属性ボーナス+8%。

    対象が精鋭以上のときだけ（`battle_helpers.target_is_elite`。対象のモデルが無ければ常時）。
    """
    EFFECT = "精鋭以上の対象へ攻撃する時、火属性ボーナス+8%。"

    name = "crimson_burn_attack"

    FIRE_ELEMENT_BONUS = 0.08

    def modify_final(self, context):
        if target_is_elite(context.battle_state):
            context.final_stat.fire_element_bonus += self.FIRE_ELEMENT_BONUS


class CrimsonResolve(Ability):
    """紅蓮の覚悟: 満タンでも自動では熱き戦意に入らず、究極スキルの使用時にゲージが満タンなら入る。
    熱き戦意中は火属性ボーナス+15%。"""
    EFFECT = "炎舞ゲージが満タンでも自動では熱き戦意に入らず、究極スキルの使用時にゲージが満タンなら入る。熱き戦意中は火属性ボーナス+15%。"

    name = "crimson_resolve"

    FIRE_ELEMENT_BONUS = 0.15

    def on_cast(self, skill, simulator):
        from game_data.job_passives.twin_striker_crimson import gauge_is_full, start_boiling
        if skill.skill_type == "ultimate" and gauge_is_full(simulator.state):
            start_boiling(simulator)

    def modify_final(self, context):
        if crimson_boiling(context.battle_state):
            context.final_stat.fire_element_bonus += self.FIRE_ELEMENT_BONUS


class InfernoMastery(Ability):
    """業炎の極意

    イグニッション発動時に炎魂5スタック、かつ効果中は炎魂が減少しない。
    イグニッションの有効中は筋力+15%。

    「炎魂が減少しない」は**ほぼ no-op**（frame_soul の持続10秒＝時間減衰そのものが
    ResourceManager に無いので、放っておいても減らない）。実際に減る経路は
    墜炎の宿命による消費だけなので、そちらがこのアビリティの有無を見て消費を止めている。
    """
    EFFECT = "イグニッションの発動時に炎魂を5スタック獲得し、効果中は炎魂が減少しない。イグニッションの効果中は筋力+15%。"

    name = "crimson_inferno_mastery"

    SOURCE_SKILL = "ignition"
    SOUL_STACKS = 5
    STRENGTH_UP = 0.15

    def modify_raw(self, context):
        if ignition_active(context.battle_state):
            context.working_stat.strength_up += self.STRENGTH_UP

    def on_cast(self, skill, simulator):
        if skill.name != self.SOURCE_SKILL:
            return
        simulator.gain_resource("frame_soul", self.SOUL_STACKS, source=self)


class FlameChain(Ability):
    """炎舞連撃

    バーニングラッシュがダメージを与えるごとに、次のラーヴァインパクト／
    クリムゾンインパクト／バーニングクロスの最終ダメージボーナス+2.5%が蓄積される
    （最大+100%、対象スキル発動でリセット）。

    on_cast はダメージ解決より前に呼ばれるので、その場でリセットすると
    そのスキル自身がボーナスを受け取れない。発動の瞬間に蓄積をスナップショットへ
    写して 0 に戻し、modify_final はスナップショットの方を読む。

    貯まるのは**直前の1回のラッシュ**のヒットだけ（新しいラッシュを使うと0に戻る）。S4炎舞3分320紫の実測:
    クロスの前にラッシュを2回（間にアクスやスイング）使った回は、計算（2回分のヒットで上限+100%）よりクロスの値が低く、
    直前のラッシュのヒットだけ（42.49秒 20ヒット＝+50%・76.84秒 27ヒット＝+67.5%）とすると比が1.00に合う
    （それまでは 0.750・0.838）。ゲームのバフ Wild Slash Combo も、次のラッシュの1ヒット目で消えている。
    """
    EFFECT = "バーニングラッシュがダメージを与えるごとに、次のラーヴァインパクト・クリムゾンインパクト・バーニングクロスの最終ダメージボーナス+2.5%を蓄積（最大+100%。対象のスキルの発動でリセット）。"

    name = "crimson_flame_chain"

    SOURCE_SKILL = "burning_rush"
    PER_HIT = 0.025
    CAP = 1.0

    def on_hit(self, context, result, simulator):
        if context.skill.name != self.SOURCE_SKILL:
            return
        count = counter(context.battle_state, "_crimson_flame_chain")
        count.value = min(self.CAP, count.value + self.PER_HIT)

    def on_cast(self, skill, simulator):
        if skill.name == self.SOURCE_SKILL:
            counter(simulator.state, "_crimson_flame_chain").value = 0.0
            return
        if skill.name not in COMBO_TARGET_SKILLS:
            return
        count = counter(simulator.state, "_crimson_flame_chain")
        snapshot(simulator.state, "_crimson_flame_chain_applied").put(
            skill.name, count.value
        )
        count.value = 0.0

    def modify_final(self, context):
        if context.skill.name not in COMBO_TARGET_SKILLS:
            return
        context.final_stat.add_final_dmg(snapshot(
            context.battle_state, "_crimson_flame_chain_applied"
        ).get(context.skill.name))


# イラプションの「その段の回数の攻撃が発生する確率」。
# P(1段)=20% / P(2段)=10% / P(3段)=5% / P(0段)=65%。
# 元の仕様文（「倍率=その時点の確率×(30%+器用さ%)」）は解釈が確定していないので、
# 確率表と段数の決定をここ1箇所にまとめてある。
ERUPTION_STAGE_CHANCES = (0.20, 0.10, 0.05)


def eruption_stage_chances(simulator):
    """その時点のイラプションの段ごとの確率。

    装備している因子が `eruption_stage_bonus(simulator)`（各段に足す確率）を持てば足す
    （S4 の第六感X4「バーニングギア中は各段+20%」）。足すものが無ければ定数そのもの。
    """
    bonus = 0.0
    for factor in simulator.character.factors or ():
        hook = getattr(factor, "eruption_stage_bonus", None)
        if hook is not None:
            bonus += hook(simulator)
    if not bonus:
        return ERUPTION_STAGE_CHANCES
    return tuple(chance + bonus for chance in ERUPTION_STAGE_CHANCES)


def capped_stage_chances(chances):
    """段の確率の合計が1を超えるときは、比例で縮めて合計を1にする（超えなければそのまま）。

    第六感X4 とバーニングギア（各段+20%）にイラプション［幸運］の上乗せが重なると合計が1を超える。6分間の2つの
    測定の約6450ヒットでは必ずどれかの段が出て、割合は 1/2/3段 44.9/30.5/24.5%。比例で縮める形は 43.2/31.4/25.4%、
    3段目から埋める形は 41.8/32.2/26.1% で、後者は合わない（実測は1段目がさらに多く、比例で縮める形も仮）。
    """
    total = plain_sum(chances)
    if total <= 1:
        return chances
    return tuple(chance / total for chance in chances)


def expected_stages(chances):
    return plain_sum((i + 1) * chance for i, chance in enumerate(chances))


def eruption_stage_count(rng, chances=ERUPTION_STAGE_CHANCES):
    """1回の抽選で追加される段数（0〜3）を返す。"""
    roll = rng.random()
    threshold = 0.0
    for count in range(len(chances), 0, -1):
        threshold += chances[count - 1]
        if roll < threshold:
            return count
    return 0


def trigger_eruptions(simulator, context, ratio, fixed, chances, rng_key, source_skill=None):
    """発動元のヒット（`context`）が当たった敵ごとにイラプションの段数を抽選して発動する。

    5体のかかしの1分間の実測で、1段目のヒットが5体でまとまらずにばらばらに出ていた（段ごとの割合は
    ラッシュの1139ヒットに対して 19.1%/8.8%/5.0% で、敵ごとの 20/10/5% と誤差の範囲）。同じ段数になった
    敵はまとめて1つのイラプション（`max_targets` がその体数）にし、**抽選した敵に当てる**（`Skill.target_indices`）。
    S4炎舞3分5体の実測で、イラプションの1ヒットには特殊攻撃のスタックがある敵と無い敵の2つの値（比0.8876）があり、
    生きている先頭から数えると（アクスが当たる敵と同じなので）ほとんどがスタックのある方になっていた。対象が1体（または無し）なら抽選は1回で、従来と同じ。

    期待値モードは抽選せず、期待段数を damage_weight に載せた1発を発動元が当たった全員に当てる。
    """
    target = target_state(context.battle_state)
    struck = (target.struck_indices(context.skill, context.attack) if target is not None
              else [None])
    if not struck:
        return
    chances = capped_stage_chances(chances)
    if simulator.accumulate_events:
        eruption = Eruption(ratio=ratio, fixed=fixed, count=1, max_targets=len(struck))
        eruption.source_skill = source_skill
        eruption.damage_weight = expected_stages(chances)
        if target is not None:
            eruption.target_indices = tuple(struck)
        simulator.trigger_skill(eruption)
        return

    rng = simulator.random(rng_key)
    targets_by_count = {}
    for index in struck:
        count = eruption_stage_count(rng, chances)
        if count:
            targets_by_count.setdefault(count, []).append(index)
    for count, indices in sorted(targets_by_count.items()):
        eruption = Eruption(ratio=ratio, fixed=fixed, count=count, max_targets=len(indices))
        eruption.source_skill = source_skill
        if target is not None:
            # 抽選した敵に当てる（先頭から数えると、特殊攻撃のスタックのある敵に偏る）
            eruption.target_indices = tuple(indices)
        simulator.trigger_skill(eruption)


class EruptionFlameDance(Ability):
    """イラプション［炎舞］

    バーニングラッシュでイラプションを発動可能になるが、幸運の一撃は発生しなくなる。
    イラプションの与ダメージ倍率を「発動元スキル倍率×［30%+会心確率］」へ変更。

    **発動元の固定値（ラッシュの600）はそのまま**乗る（「30%＋会心確率」を掛けない）。S4炎舞3分320紫の実測: 実測の
    イラプション（会心でない157ヒット）を、同じ時刻のラッシュのヒットから出た計算のイラプションと並べると、実測÷計算が
    会心率で変わり、会心率18%で1.051・21%で1.044・34%で1.028・43%で1.017・55%で1.008（発動元のラッシュは同じヒットで1.000）。
    0.952＋0.048÷(0.3＋会心率) の形にそろい、固定値の分（ラッシュの非会心の約4.8%）が縮まずに乗っている形と合う。
    """
    EFFECT = "バーニングラッシュでイラプションが発動するようになるが、幸運の一撃は発生しなくなる。イラプションのダメージ倍率を「発動元スキルの倍率×（30%＋会心確率）」に変更。"

    name = "crimson_eruption"

    SOURCE_SKILL = "burning_rush"
    BASE_RATIO = 0.30

    # 「幸運の一撃は発生しなくなる」対象。イラプション自身と、その発動元。
    NO_LUCK_SKILLS = ("burning_rush", "eruption")

    def modify_final(self, context):
        # 率（final_stat.luck）を0にするのではなくフラグを立てる。modify_final は
        # gather_modifiers の並び順に呼ばれるので、後ろにいる Modifier
        # （因子「イマジンインパクトの専用効果」が luck += 0.01 する等）が
        # 足し戻すと、率を0にするやり方では黙って復活してしまう。
        #
        # なお TwinStrikerCommonPassive（Job.passives なのでアビリティより先に走る）の
        # 「幸運確率 ≧ 会心確率なら幸運ダメージ、そうでなければ会心ダメージを伸ばす」は
        # フラグを見ていないので、対象スキルに対して（発生しない）幸運ダメージ側を
        # 伸ばすことがある。伸ばす先が無駄になるだけで、幸運の一撃は出ない。
        if context.skill.name in self.NO_LUCK_SKILLS:
            context.final_stat.lucky_disabled = True

    def on_hit(self, context, result, simulator):
        if context.skill.name != self.SOURCE_SKILL:
            return
        # 「発動元スキル倍率×［30%+会心確率］」。発動元の固定値はそのまま（ラッシュは 210%＋600）
        scale = self.BASE_RATIO + context.final_stat.crit
        ratio = context.attack.ratio * scale
        if ratio <= 0:
            return
        fixed = context.attack.fixed

        trigger_eruptions(simulator, context, ratio, fixed, eruption_stage_chances(simulator),
                          "crimson_eruption")


class FallenFlameFate(Ability):
    """墜炎の宿命

    クロス／ラーヴァ／クリムゾン発動時、炎魂を最大2スタック消費。
    1スタックにつきその回のスキルの火属性ボーナス+10%。

    「業炎の極意」の「イグニッション中は炎魂が減少しない」が効いている間は、
    スタック数を数えるだけで実際には減らさない。
    炎舞連撃と同じく、発動の瞬間に決まる量なのでスナップショット経由で modify_final へ渡す。
    """
    EFFECT = "バーニングクロス・ラーヴァインパクト・クリムゾンインパクトの発動時に炎魂を最大2スタック消費し、1スタックにつきその回の火属性ボーナス+10%。"

    name = "crimson_fallen_flame_fate"

    MAX_CONSUMED = 2
    FIRE_ELEMENT_BONUS_PER_STACK = 0.10

    def on_cast(self, skill, simulator):
        if skill.name not in COMBO_TARGET_SKILLS:
            return
        souls = resource(simulator.state, "frame_soul")
        used = 0 if souls is None else min(self.MAX_CONSUMED, int(souls.current))

        if used and not self._retains_souls(simulator):
            simulator.spend_resource("frame_soul", used, source=self)

        snapshot(simulator.state, "_crimson_fallen_flame_fate").put(skill.name, used)

    def _retains_souls(self, simulator):
        """「業炎の極意」のイグニッション中（炎魂が減少しない）か。"""
        if not ignition_active(simulator.state):
            return False
        return any(
            isinstance(ability, InfernoMastery)
            for ability in simulator.character.abilities or ()
        )

    def modify_final(self, context):
        if context.skill.name not in COMBO_TARGET_SKILLS:
            return
        used = snapshot(
            context.battle_state, "_crimson_fallen_flame_fate"
        ).get(context.skill.name)
        context.final_stat.fire_element_bonus += (
            used * self.FIRE_ELEMENT_BONUS_PER_STACK
        )


class FlameCrit(Ability):
    """炎舞会心

    炎舞ゲージが50%を超えている時、火属性攻撃力+50%。

    率なので生ステータスへの乗算値（atk_fire_element_up）へ積む
    （StatCalculator.build_final が最後に1回だけ掛ける）。
    """
    EFFECT = "炎舞ゲージが50%を超えている時、火属性攻撃力+50%。"

    name = "crimson_flame_crit"

    GAUGE_THRESHOLD = 50
    FIRE_ATK_UP = 0.5

    def modify_raw(self, context):
        gauge = crimson_gauge_percent(context.battle_state)
        if gauge <= self.GAUGE_THRESHOLD:
            return
        context.working_stat.atk_fire_element_up += self.FIRE_ATK_UP


class FlameFlash(Ability):
    """炎舞一閃

    バーニングラッシュで会心を与え続けると、ラッシュのボタンが攻撃力500%の最後の一撃に変わる（**派生**）。
    会心1回につき最後の一撃に最終ダメージ+3%（最大+100%）。

    派生している間にラッシュを押すと、ラッシュの代わりに最後の一撃が単独で出る（`BurningRush.derived_ready`。ラッシュの
    継続中に押せばラッシュは終わる。ラッシュの後のロックの間でも押せる）。

    ゲーム内の説明は「累計10回」だが、S4炎舞の極320・3分間の実測（派生34回）では、どの派生もラッシュの会心の累計が
    **12の倍数**になったときに付いていた。累計は最後の一撃を使っても戻らず、派生したまま次の12回に届いても派生は1つ。
    最終ダメージに数える会心は、直前の1回のラッシュの分（`FinalStrike`）。
    """
    EFFECT = "バーニングラッシュで累計12回会心を与えると、バーニングラッシュが攻撃力500%の「最後の一撃」に派生する。直前のバーニングラッシュの会心1回につき最後の一撃の最終ダメージ+3%（最大+100%）。"

    name = "crimson_flame_flash"

    SOURCE_SKILL = "burning_rush"
    CRIT_THRESHOLD = 12

    def on_cast(self, skill, simulator):
        if skill.name == self.SOURCE_SKILL:
            counter(simulator.state, _FLASH_CRITS).value = 0

    def on_hit(self, context, result, simulator):
        if context.skill.name != self.SOURCE_SKILL:
            return
        state = context.battle_state
        if simulator.accumulate_events:
            # 期待値モードでは会心の判定（rng）に依存させない。会心率をそのまま積んで
            # おかないと、ダメージだけ期待値なのに派生の回数が seed で変わってしまう。
            crits = min(max(context.final_stat.crit, 0.0), 1.0)
        elif result.critical:
            crits = 1
        else:
            return
        counter(state, _FLASH_CRITS).value += crits
        count = counter(state, _FLASH_COUNT)
        count.value += crits
        if count.value >= self.CRIT_THRESHOLD - 1e-9:
            # 派生済みでも数は進み続け、12回ごとに0へ戻る（使っても戻らない）
            count.value -= self.CRIT_THRESHOLD
            counter(state, _FLASH_READY).value = 1


# 炎舞一閃の状態: 12回までの数（炎舞のスタック）・派生しているか・直前のラッシュの会心の数
_FLASH_COUNT = "_crimson_flame_flash"
_FLASH_READY = "_crimson_flame_flash_ready"
_FLASH_CRITS = "_crimson_flame_flash_crits"


def final_strike_ready(battle_state):
    """ラッシュのボタンが最後の一撃に変わっているか。"""
    return counter(battle_state, _FLASH_READY).value > 0


def use_final_strike(simulator):
    """派生した最後の一撃を押す。派生していなければ何もせず False（`use_crimson_impact` と同じ形）。

    ラッシュの継続中に押せば継続は止まり、ラッシュが終わった後のロックの間でも押せる。
    """
    state = simulator.state
    if not final_strike_ready(state):
        return False
    crits = counter(state, _FLASH_CRITS).value
    counter(state, _FLASH_READY).value = 0
    counter(state, _FLASH_CRITS).value = 0
    fire_final_strike(simulator, crits)
    return True


def fire_final_strike(simulator, crits):
    """会心 `crits` 回ぶんの最後の一撃を出す（発動時間が明けるまで次の操作を待たせる）。"""
    state = simulator.state
    if state.activity is not None:
        simulator.activity_manager.cancel(simulator, "other_skill")
    skill = FinalStrike(crits)
    timing = simulator.timing.for_skill(simulator, skill)
    state.busy_until = max(state.busy_until, state.time + timing.activation_time)
    if simulator.debug_log is not None:
        simulator.debug_log.log_derived_press(state.time, skill, state.time + timing.activation_time)
    state.last_pressed = skill
    simulator.trigger_skill(skill)


class FallingFlameDanceSecond(Ability):
    """墜炎ノ舞・弐式

    ラーヴァインパクトとクリムゾンインパクトに火属性ボーナス+15%。
    炎舞エリア内では追加で+15%。
    """
    EFFECT = "ラーヴァインパクトとクリムゾンインパクトの火属性ボーナス+15%。炎舞エリア内では追加で+15%。"

    name = "crimson_falling_flame_dance_second"

    # 炎舞エリアのダメージには**乗らない**（因子なしのエリアの実測が、弐式ぶんの ×1.247 だけ
    # 低かった。skills/twin_striker_crimson.py の FlameArea 参照）。「エリア内で追加+15%」が
    # 効くのはクリムゾンインパクトの2・3ヒット目だけになる。
    TARGET_SKILLS = ("lava_impact", "crimson_impact")
    FIRE_ELEMENT_BONUS = 0.15
    FLAME_AREA_BONUS = 0.15

    def modify_final(self, context):
        if context.skill.name not in self.TARGET_SKILLS:
            return
        bonus = self.FIRE_ELEMENT_BONUS
        if in_flame_area(context.battle_state):
            bonus += self.FLAME_AREA_BONUS
        context.final_stat.fire_element_bonus += bonus


class FlameAcceleration(Ability):
    """炎舞加速

    バーニングラッシュの攻撃速度+20%。

    バーニングラッシュは `channel_uses_attack_speed = True`（継続の間隔を詠唱速度では
    なく攻撃速度で短縮する例外）なので、この +20% がそのままダメージの間隔を縮める。
    支払いの間隔（PAYMENT_INTERVAL）は速度で縮まないため、同じリソースで出せる
    ヒット数が増える形になる。
    """
    EFFECT = "バーニングラッシュの攻撃速度+20%。"

    name = "crimson_flame_acceleration"

    TARGET_SKILL = "burning_rush"
    ATTACK_SPEED = 0.20

    def modify_final(self, context):
        if context.skill.name != self.TARGET_SKILL:
            return
        context.final_stat.attack_speed += self.ATTACK_SPEED


class FlameDanceUltimate(Ability):
    """炎舞奥義

    バーニングラッシュでダメージを与えると、12%+ファスト%÷2.5 の固定確率で
    炎舞血脈+1スタック。7スタックでフレイムスピンを発動し、炎舞血脈のスタック数がリセット。

    炎舞血脈はリソース（Job.resources）ではなくこのアビリティ専用のカウンタなので、
    BattleState の動的属性として持つ。
    """
    EFFECT = "バーニングラッシュでダメージを与えると、12%＋ファスト%÷2.5 の固定確率で炎舞血脈+1スタック。7スタックでフレイムスピンが発動し、スタックがリセットされる。"

    name = "crimson_flame_dance_ultimate"

    SOURCE_SKILL = "burning_rush"
    BASE_CHANCE = 0.12
    FAST_DIVISOR = 2.5
    STACKS_PER_SPIN = 7

    def on_hit(self, context, result, simulator):
        if context.skill.name != self.SOURCE_SKILL:
            return
        chance = min(
            1.0, self.BASE_CHANCE + context.final_stat.fast / self.FAST_DIVISOR
        )

        count = counter(context.battle_state, "_crimson_flame_bloodline")
        # 期待値モードでは抽選せず確率そのものを積む（発動回数を seed に依存させない）。
        #
        # 閾値で発動する仕組みなので、期待値モードは構造的にやや控えめに出る:
        # スタックは floor で切られ、戦闘の終わりに残った端数は落ちる。
        # 決定論の1本道では floor(E[スタック]/7) しか出せないのに対し、乱択平均は
        # E[floor(スタック/7)] なので、両者は原理的に一致しない
        # （1ヒットあたり chance/7 発ぶんを重み付けで毎回撃つ形にすると端数は
        #  落ちなくなるが、今度は上振れするうえ、増えたダメージが炎舞ゲージへ回って
        #  バーニングラッシュの継続まで伸びてしまい、戦闘の形そのものが変わる）。
        # 獲得数の倍率は S4 の特異点X4（`BLOODLINE_GAIN_MULTIPLIER`）。S3 では1
        gain = factor_product(simulator.character, "BLOODLINE_GAIN_MULTIPLIER")
        count.value += gain * (
            chance if simulator.accumulate_events
            else (1 if simulator.random("crimson_flame_bloodline").random() < chance else 0)
        )
        while count.value >= self.STACKS_PER_SPIN:
            # 発動中のフレイムスピンに重なると不発になるが、炎舞血脈のスタックは
            # そのままリセットされる（ゲーム内の説明）。
            count.value -= self.STACKS_PER_SPIN
            try_trigger_flame_spin(simulator, FlameSpin())


class StarfireStack(Modifier):
    """星火のバフ（1スタックにつき火属性攻撃力+22。タイマーはスタック全体で1つ）。"""

    FIRE_ELEMENT_ATK = 22
    affects_recast_speed = False   # 火属性攻撃力だけを足す

    def __init__(self, stacks=1):
        self.stacks = stacks

    def modify_active_raw(self, context):
        context.working_stat.atk_fire_element += self.FIRE_ELEMENT_ATK * self.stacks


class Starfire(Ability):
    """星火

    マスタリースキルでダメージを与えると、その後10秒間、火属性攻撃力+22。最大10スタック。
    """
    EFFECT = "マスタリースキルでダメージを与えると、その後10秒間、火属性攻撃力+22（最大10スタック）。"

    name = "crimson_starfire"

    DURATION = 10
    CAP = 10

    def on_hit(self, context, result, simulator):
        if context.skill.skill_type != "mastery":
            return
        add_stacks(simulator, StarfireStack, StarfireStack, 1, self.CAP, self.DURATION)


class FlameAreaSpiritFire(Ability):
    """炎舞エリア・霊火

    炎舞エリア内では霊火回復効率+30%。炎舞エリア内ではバーニングラッシュダメージ+50%。

    「霊火回復効率」はイグニッションの「生成される霊火+X%」と同じバケット
    （WorkingStat.frame_energy_up）。獲得側 gain_frame_energy が (1 + これ) を掛ける。
    """
    EFFECT = "炎舞エリア内では、霊火回復効率+30%・バーニングラッシュのダメージ+50%。"

    name = "crimson_flame_area_spirit_fire"

    TARGET_SKILL = "burning_rush"
    FRAME_ENERGY_UP = 0.30
    DAMAGE_UP = 0.50

    def modify_raw(self, context):
        if in_flame_area(context.battle_state):
            context.working_stat.frame_energy_up += self.FRAME_ENERGY_UP

    def modify_final(self, context):
        if context.skill.name != self.TARGET_SKILL:
            return
        if in_flame_area(context.battle_state):
            context.final_stat.skill_dmg_bonus += self.DAMAGE_UP


class SpiritFireHarvest(Ability):
    """霊火刈奪

    対象の撃破に参加すると霊火+5。
    撃破は `Target.mortal` の対象でHPが0になったときだけ起きる（`Modifier.on_kill`）。
    撃破に「参加」したかは、自分の攻撃で撃破した（＝戦闘中の撃破はすべて自分）とみなす（**仮**）。
    獲得は他の霊火の生成と同じく `gain_frame_energy`（イグニッションの+100%を受ける。**仮**）。
    """
    EFFECT = "対象の撃破に参加すると霊火+5。"

    name = "crimson_spirit_fire_harvest"

    FRAME_ENERGY = 5

    def on_kill(self, context, simulator):
        gain_frame_energy(simulator, self.FRAME_ENERGY, context.skill)
