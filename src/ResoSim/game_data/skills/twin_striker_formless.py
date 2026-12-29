"""双炎型（Twin Striker Formless）専用のスキル。

型間で共通のスキル（ブレイズスイング・ツインラッシュ・ラースアクス・アクススパイラル・
バーニングギアなど）は twin_striker_common.py にある。倍率はゲーム内の表示か実測、時間は実測。

S4 でもスキルの数値は S3 のまま（S4 のアップデート予告に双炎型のスキルの変更は無い。仮）。

- スパイラルブロウ（特殊攻撃）: 560%+1600・リキャスト3秒・霊火+15（空振りでも回復）・2ヒット
- クリムゾンブロウ: アビリティ「クリムゾンブロウ」でスパイラルブロウが派生したもの（2段）。
  倍率は「攻撃力の900%（威力はスパイラルブロウのレベル/ランクアップに応じてアップ）」（ゲーム内の表示）。
  熾炎はアビリティ「クリムゾンブロウ」（`abilities/twin_striker_formless.py`）が付ける

時間は実測（双炎ランクなし・炎魂0・ファスト36.81%・素の攻撃速度58.86%。`MEASURED_AT_FORMLESS`）。
"""

from dataclasses import replace

from game_data.battle_helpers import counter, state_of
from game_data.skills.skill import Attack, Skill
from game_data.skills.skill_grades import GradedSkill, derived_class
from game_data.skills.skill_rank_tables import value
from game_data.skills.twin_striker_common import gain_frame_energy, regenerate_stamina


SPIRAL_BLOW = "spiral_blow"
CRIMSON_BLOW = "crimson_blow"
CRIMSON_BLOW_2 = "crimson_blow_2"

# スパイラルブロウ・クリムゾンブロウを測った攻撃速度（素の攻撃速度58.86%・炎魂0）
MEASURED_AT_FORMLESS = 1 + 0.5886


# エネルギー回流を測った攻撃速度（40.78%。炎魂5だがロールスキルには炎魂の加速は乗らない）
MEASURED_AT_SKILLS = 1 + 0.4078


def measured_formless(cast, *hits, at=MEASURED_AT_FORMLESS):
    """実測（発動→次のスキルまでの秒、発動→各ヒットの秒）を (基準の発動時間, ヒットの位置の割合) に直す。"""
    return cast * at, tuple(hit / cast for hit in hits)


def _split(ratio, fixed, fractions):
    """合計の倍率・固定値をヒット数で等分した攻撃の並び（等分は仮）。"""
    count = len(fractions)
    return tuple(Attack(at=at, ratio=ratio / count, fixed=fixed / count) for at in fractions)

# クリムゾンブロウを押せる状態か（BattleState の動的属性。Modifier に可変状態を持たせない規約）
CRIMSON_BLOW_ARMED = "_formless_crimson_blow_armed"


def crimson_blow_ready(battle_state):
    """スパイラルブロウがクリムゾンブロウへ派生しているか。

    2段目を押せる間（1段目から4秒）に起きた派生は、2段目を押さずにその4秒が過ぎると一緒に消える（`arm_crimson_blow`）。
    """
    if counter(battle_state, CRIMSON_BLOW_ARMED).value <= 0:
        return False
    return battle_state.time <= _crimson_blow_chain(battle_state).armed_until


def arm_crimson_blow(battle_state):
    """スパイラルブロウをクリムゾンブロウへ派生させる。

    **2段目を押せる間に派生すると、その間に2段目を押さなければ派生は消える**（S4双炎型3分320 の X2 の2つめの測定
    （エンカウンター46）で、1段目の後のギア・ランクの獲得で付いた Soaring Flame が、2段目の窓 Removing Soaring Flame
    （4秒）と同じ時刻に消えていた。72.9秒・171.1秒。その後に押したスパイラルブロウはスパイラルブロウとして出ている）。
    2段目を押したときに消えるのは `use_crimson_blow`。
    """
    counter(battle_state, CRIMSON_BLOW_ARMED).value = 1
    chain = _crimson_blow_chain(battle_state)
    chain.armed_until = chain.deadline if battle_state.time <= chain.deadline else float("inf")


class _CrimsonBlowChain:
    """クリムゾンブロウの2段目を押せる期限と、派生が消える時刻（BattleState の動的属性）。"""

    def __init__(self):
        self.deadline = float("-inf")
        self.armed_until = float("inf")


def _crimson_blow_chain(battle_state):
    return state_of(battle_state, "_formless_crimson_blow_chain", _CrimsonBlowChain)


def crimson_blow_follow_up_ready(battle_state):
    """クリムゾンブロウの2段目を押せるか（1段目の発動から4秒以内）。"""
    return battle_state.time <= _crimson_blow_chain(battle_state).deadline


class SpiralBlow(GradedSkill, Skill):
    """スパイラルブロウ（双炎型・特殊攻撃）

    物理ダメージを与え、霊火を15pt回復する（空振りでも回復）。

    説明は560%+1600・リキャスト3秒。実測で2ヒット（発動から0.25秒・0.45秒）、次のスキルまで0.55秒（今は0.56秒。`_CRIMSON_BLOW_STAGE_1` の注）、炎魂+2
    （1ヒットごと。共通アビリティのまま）。2ヒットは等分（実測で同値）。説明どおりの値で、火属性攻撃力25/212
    （虚蝕2部位）・炎魂0/5の測定が±4以内で合う。
    クリムゾンブロウへ派生している間はボタンが入れ替わるので、押すとクリムゾンブロウ1段目が出る（`derived_ready`。
    スパイラルブロウのリキャスト中でも出る）。押し直しはしない（ボタンを1回押す操作。炎舞の最後の一撃とは違う）。
    派生したほうは `use_crimson_blow`（ローテーションの `Call`）でも押せる。
    """

    name = SPIRAL_BLOW
    skill_type = "special"
    recast = 3
    is_melee = True
    cast_time, _HITS = measured_formless(0.56, 0.25, 0.43)
    RATIO = 5.60
    FIXED = 1600
    attacks = _split(RATIO, FIXED, _HITS)

    FRAME_ENERGY = 15

    @classmethod
    def rank_props(cls, grade, level):
        ratio, fixed = value("spiral_blow", grade, level)
        return dict(RATIO=ratio, FIXED=fixed, attacks=_split(ratio, fixed, cls._HITS))

    def derived_ready(self, simulator):
        return crimson_blow_ready(simulator.state)

    def press_derived(self, simulator):
        """クリムゾンブロウ1段目を出す（押し直さないので None）。"""
        use_crimson_blow(simulator)
        return None

    def on_finish(self, simulator):
        gain_frame_energy(simulator, self.FRAME_ENERGY, self)


# クリムゾンブロウの段ごとの実測（1段目の発動からの秒）: 1段目は0.3秒付近でヒット・0.59秒で2段目を押せた、
# 2段目は0.97秒でヒット・1.31秒に終わった。1段目はその後、S4 のオートアシストの6分間の実測2つの手の間隔から
# 0.21秒でヒット・0.52秒で2段目に直した（スパイラルブロウの0.56秒・2ヒット目0.43秒も同じ実測から。オートアシストの判定の遅れを除いた長さ）。どちらも1ヒット（同時に見えた残りはイラプション）
_CRIMSON_BLOW_STAGE_1 = measured_formless(0.52, 0.21)
_CRIMSON_BLOW_STAGE_2 = measured_formless(1.31 - 0.59, 0.97 - 0.59)

# 段ごとの倍率は 420%+1200・840%+2400（ちょうど1:2。固定値はほかのスキルと同じ 倍率×2000/7）。
# ゲーム内の説明の「攻撃力の900%」は、G0 の2段の合計（300%＋600%）と一致する。
# S4双炎型の3分間の実測2つで、1ヒット（会心でないもの）の実測÷計算が 1.008〜1.016 でほかのスキル（1.005〜1.027）とそろう。
# 以前の 462%+1320・924%+2640（ちょうど1.1倍）は S3 の測定から、攻撃力と精錬値の違う2つの測定で倍率と固定値を別々に解いたもの
# （対象は少し削れた状態・緋炎追撃0・炎魂5・熾炎なし。全装備 29,986/61,368・護符を外す 27,139/55,541 が4つとも0.03%以内）で、
# S4 の実測ではどのヒットも 0.905〜0.91 倍だった（同じ時点のスパイラルブロウとの比。対象のHP・スタックによらず一定）。
# S3 から S4 で値が変わったのか、S3 の測定に何かが乗っていたのかは分からない（S3 と S4 で計算の形は同じ）
CRIMSON_BLOW_STAGE_1_RATIO = 4.20
CRIMSON_BLOW_STAGE_2_RATIO = 8.40


# スパイラルブロウの合計に対する段ごとの比（ランク・レベルはスパイラルブロウに従う）
CRIMSON_BLOW_STAGE_1_SHARE = 0.75
CRIMSON_BLOW_STAGE_2_SHARE = 1.5


def _crimson_blow_attack(stage, ratio):
    return (Attack(at=stage[1][0], ratio=ratio, fixed=ratio * 2000 / 7),)


def _crimson_blow_rank(attack, share, grade, level):
    ratio, fixed = value("spiral_blow", grade, level)
    return dict(attacks=(replace(attack, ratio=ratio * share, fixed=fixed * share),))


class CrimsonBlow(GradedSkill, Skill):
    """クリムゾンブロウ1段目（アビリティ「クリムゾンブロウ」によるスパイラルブロウの派生）

    2段あり、1段目の発動から4秒以内に2段目（`CrimsonBlowStage2`）を押せる（実測）。どちらの段も1ヒット。

    - 時間は実測: 1段目は発動から0.3秒でヒット・0.59秒で2段目を押せる。2段目は発動から0.38秒でヒット・0.72秒で終わる
    - 霊火は1段目+15・2段目+10、炎魂は1段ごとに1つ（実測）
    - 倍率は実測のダメージから割り戻した 420%・840%（`CRIMSON_BLOW_STAGE_*_RATIO`。ゲーム内の説明の
      「攻撃力の900%」は G0 の2段の合計）
    - リキャストを持たない派生スキルで、`use_crimson_blow` が `Simulator.trigger_skill` で撃つ。
      熾炎はアビリティ側が付ける。双炎ランクではスパイラルブロウと同じスキルとして数える（`rank_skill_name`）
    """

    name = CRIMSON_BLOW
    skill_type = "special"
    is_melee = True
    cast_time = _CRIMSON_BLOW_STAGE_1[0]
    attacks = _crimson_blow_attack(_CRIMSON_BLOW_STAGE_1, CRIMSON_BLOW_STAGE_1_RATIO)

    FRAME_ENERGY = 15
    # 1段目の発動から2段目を押せる期限
    FOLLOW_UP_WINDOW = 4
    RANK_SOURCE = SPIRAL_BLOW

    @classmethod
    def rank_props(cls, grade, level):
        return _crimson_blow_rank(cls.attacks[0], CRIMSON_BLOW_STAGE_1_SHARE, grade, level)

    def on_finish(self, simulator):
        # 派生スキルは trigger_skill（free）で撃つので、発動の瞬間に on_finish が呼ばれる
        _crimson_blow_chain(simulator.state).deadline = simulator.state.time + self.FOLLOW_UP_WINDOW
        gain_frame_energy(simulator, self.FRAME_ENERGY, self)


class CrimsonBlowStage2(GradedSkill, Skill):
    """クリムゾンブロウ2段目（1段目の発動から4秒以内に押せる）。1ヒット・霊火+10。"""

    max_targets = 1     # 主対象だけ（かかし5体の実測2つで126回すべて。1段目は5体に当たる）

    name = CRIMSON_BLOW_2
    skill_type = "special"
    is_melee = True
    cast_time = _CRIMSON_BLOW_STAGE_2[0]
    attacks = _crimson_blow_attack(_CRIMSON_BLOW_STAGE_2, CRIMSON_BLOW_STAGE_2_RATIO)

    FRAME_ENERGY = 10
    RANK_SOURCE = SPIRAL_BLOW

    @classmethod
    def rank_props(cls, grade, level):
        return _crimson_blow_rank(cls.attacks[0], CRIMSON_BLOW_STAGE_2_SHARE, grade, level)

    def on_finish(self, simulator):
        gain_frame_energy(simulator, self.FRAME_ENERGY, self)


def use_crimson_blow(simulator):
    """派生したクリムゾンブロウを押す（2段目を押せる間は2段目、そうでなく派生していれば1段目）。押せなければ False。

    炎舞の `use_crimson_impact` と同じ形: 派生スキルなので `trigger_skill` で撃ち、
    発動時間が明けるまで次の操作を待たせる。継続中のスキル（アクススパイラル）は止める。

    **2段目を押せる間（1段目から4秒）に派生しても、押すと2段目が出て、その派生は消える**（S4双炎型3分320の実測で、
    1段目の後に発動したバーニングギアの派生（Soaring Flame）が2段目の使用で消え、次のクリムゾンブロウは次の派生の後だった。
    1段目の使用と同時に付いた派生も2段目の使用で消えている。以前は派生を先にしていて、2段目の代わりに1段目が出ていた）。
    """
    state = simulator.state
    if crimson_blow_follow_up_ready(state):
        _crimson_blow_chain(state).deadline = float("-inf")
        counter(state, CRIMSON_BLOW_ARMED).value = 0
        skill = derived_class(simulator.character, CrimsonBlowStage2)()
    elif crimson_blow_ready(state):
        counter(state, CRIMSON_BLOW_ARMED).value = 0
        skill = derived_class(simulator.character, CrimsonBlow)()
    else:
        return False
    if state.activity is not None:
        simulator.activity_manager.cancel(simulator, "other_skill")
    timing = simulator.timing.for_skill(simulator, skill)
    state.busy_until = max(state.busy_until, state.time + timing.activation_time)
    if simulator.debug_log is not None:
        simulator.debug_log.log_derived_press(state.time, skill, state.time + timing.activation_time)
    state.last_pressed = skill   # 押して出す手（ブレイズスイングの段が1段目に戻る）
    simulator.trigger_skill(skill)
    return True


class EnergyReflux(Skill):
    """エネルギー回流（ロールスキル）

    スタミナを直ちに最大の50%回復する（maxroll の双炎型ガイド。敵に向けて使う）。リキャスト30秒（ゲーム内で確認）。
    ロールスキルは「クラススキル」ではないので、バーニングギアのリキャスト加速は掛からない
    （`BurningGear.Buff` が `skill_type="role"` を外す）。双炎ランクも上げない。

    時間は実測（攻撃速度40.78%）: 発動から次のスキルまで0.57秒、0.4秒後に1ダメージ（`flat_damage`）。
    攻撃速度で縮むか・スタミナが戻るのがいつかは分からない（縮む・発動の瞬間とした。仮）。
    """

    name = "energy_reflux"
    skill_type = "role"
    recast = 30
    cast_time, _HITS = measured_formless(0.57, 0.40, at=MEASURED_AT_SKILLS)
    attacks = (Attack(at=_HITS[0], ratio=0, fixed=0),)
    flat_damage = 1
    can_be_lucky = False

    STAMINA_RATE = 0.5

    def on_finish(self, simulator):
        regenerate_stamina(simulator)
        stamina = simulator.state.resources.get("stamina")
        simulator.gain_resource("stamina", stamina.maximum * self.STAMINA_RATE, source=self)
