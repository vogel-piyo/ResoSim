"""ツインストライカーの型間で共通のスキル。

型固有（炎舞）のスキルは twin_striker_crimson.py にある。
クラスに書いてある倍率・固定値は G6・Lv30 のもの。ランク・レベルは選べる（`skill_grades.GradedSkill`）。

後半は双炎型で使われる、炎舞でも装備できるマスタースキル（ツインラッシュ・ラースアクス・
アクススパイラル・バーニングギア）。**固定値はランクで変わらない**（アクススパイラルの G3 は 264%+880 で、G6 の
307.99%+880 と同じ固定値。ゲーム内で確認。ツインラッシュ・ラースアクスの G0 も、攻撃力を変えた実測で固定値が G6 と同じ）。
"""

from dataclasses import replace

from game_data.battle_helpers import factor_product
from game_data.skills.skill import Attack, Skill
from game_data.skills.skill_grades import GradedSkill
from game_data.skills.skill_rank_tables import GEAR_RECAST_SPEED, value
from model.modifier import Modifier


def gain_frame_energy(simulator, amount, source):
    """霊火（frame_energy）を獲得する。

    「生成される霊火+X%」（イグニッション）を通すため、スキルは
    Simulator.gain_resource を直接叩かずここを経由すること。増加率は
    WorkingStat.frame_energy_up → FinalStat.frame_energy_up から引く。

    霊火を50獲得するごとに炎魂（frame_soul）が1増える配線は
    TwinStrikerCommonPassive.on_resource_gain が持っているので、
    gain_resource を通しておけば自動的に効く。
    """
    rate = 1 + simulator.final_stat(source).frame_energy_up
    return simulator.gain_resource("frame_energy", amount * rate, source=source)


class _ComboState:
    """基本攻撃の段。

    Skill インスタンスではなく BattleState に動的属性として持たせる
    （Modifier に可変状態を持たせない規約。生成・破棄が1回のシミュレーション実行と
    一致するので状態が漏れない。前例は job_passives/twin_striker_common.py の
    _FrameEnergyProgress）。
    """

    def __init__(self, length):
        self.length = length
        self.index = -1
        # 今の段の最初のヒットの時刻（中止されたときに、ヒットが出ていたかを見る）
        self.first_hit_time = float("inf")

    def advance(self):
        self.index = (self.index + 1) % self.length
        return self.index


def _combo_state(battle_state, length):
    state = getattr(battle_state, "_blazing_swing_combo", None)
    if state is None:
        state = _ComboState(length)
        battle_state._blazing_swing_combo = state
    return state


# ブレイズスイングの段ごとの実測（双炎型・攻撃速度39.53%・最初の発動からの秒。測定）:
# (段の開始, ヒット, 次の段の開始（4段目は終了）)
SWING_MEASURED_AT = 1 + 0.3953
_SWING_TIMELINE = (
    (0.00, (0.26,), 0.32),
    (0.32, (0.50, 0.75), 0.95),
    (0.95, (1.07, 1.31, 1.48), 1.61),
    (1.61, (2.09,), 2.46),
)
# 段の中のヒットの配分（実測のダメージ 1317 / 878・878 / 1317・700・700 / 3073）
_SWING_SHARES = ((1.0,), (0.5, 0.5), (1317 / 2717, 700 / 2717, 700 / 2717), (1.0,))
# 段ごとの合計（G6・Lv30。双炎型の実測で1ヒットの値まで一致）
_SWING_TOTALS = ((0.21, 60), (0.28, 80), (0.434, 120), (0.49, 140))
# 1段目の長さ（基準時間）。どの段もこれを発動時間とし、ヒットの位置はこれに対する割合で書く
_SWING_BASE = (_SWING_TIMELINE[0][2] - _SWING_TIMELINE[0][0]) * SWING_MEASURED_AT


def _swing_stage(timeline, shares, total):
    """(段の長さ（基準時間）, 攻撃の並び)。"""
    start, hits, end = timeline
    ratio, fixed = total
    attacks = tuple(
        Attack(at=(hit - start) * SWING_MEASURED_AT / _SWING_BASE, ratio=ratio * share, fixed=fixed * share)
        for hit, share in zip(hits, shares)
    )
    return (end - start) * SWING_MEASURED_AT, attacks


def _swing_stage_timings(totals):
    return tuple(
        _swing_stage(timeline, shares, total)
        for timeline, shares, total in zip(_SWING_TIMELINE, _SWING_SHARES, totals)
    )


class BlazingSwing(GradedSkill, Skill):
    """ブレイズスイング（基本攻撃。炎舞・双炎型で共通）

    最大4段の攻撃を行い、物理ダメージを与えて霊火を3pt回復する。
    段は**続けて使ったときだけ1つ進み**、4段目の次は1段目へ戻る。直前に押して出た手がスイングでなければ
    （ほかのスキルを挟めば）1段目から（ゲーム内で確認。S4炎舞3分320紫の実測で、ほかのスキルの後のスイングは4回とも1段目、
    続けた2回目だけ2段目）。直前の手は `BattleState.last_pressed`（発動効果は数えない）。

    段と時間は実測（`_SWING_TIMELINE`。攻撃速度で縮む）: 2段目は2ヒット・3段目は3ヒットで、段ごとに長さが違う。
    各ヒットのダメージも実測と一致する（双炎型の測定ビルド）。1段目の長さを発動時間（ヒットの位置の基準）にして、
    発動（Activity）は段の長さまで続く（`activation_length`）。長い段は `on_use` が次の手を待たせる。段は次々に押せる（リキャストなし）。
    炎魂は1ヒットごと。以前の炎舞の実測（使用→1ヒット目が基準0.33秒）とは少し違う（新しい測定では基準0.36秒）。
    """

    max_targets = 3     # 届く範囲が狭い（かかしの実測で約3体。配置で変わるので、戦闘の条件＝`Target.skill_reach` で変えられる）

    name = "blazing_swing"
    skill_type = "basic"
    is_melee = True

    FRAME_ENERGY = 3
    # 通常攻撃キャンセル（`cancelable_by`）で、押してから別のスキルを出せるまでの最短の秒（実時間）。
    # S4 の4つの3分間の実測で、アクスのヒット→クロスの1ヒット目は、スイングを挟むと直接出すより約0.08〜0.10秒遅い
    # （先行入力で最速に押している。計算の最短に対して 直接 +0.01〜0.05秒・スイングを挟む +0.12〜0.13秒）。
    # 通常攻撃のスタック（Basic Attack (Stat Symphony)）→クロスの使用は 中央0.07秒（0〜0.22秒）
    CANCEL_MIN_GAP = 0.09

    STAGE_TIMINGS = _swing_stage_timings(_SWING_TOTALS)
    STAGES = tuple(attacks for _, attacks in STAGE_TIMINGS)
    cast_time = _SWING_BASE
    # ヒットの位置を割合で持つ印（`uses_hit_fractions` は静的な `attacks` を見る）。実際の攻撃は `attacks_for`
    attacks = STAGES[0]

    @classmethod
    def rank_props(cls, grade, level):
        timings = _swing_stage_timings([value(f"swing_{i}", grade, level) for i in range(1, 5)])
        stages = tuple(attacks for _, attacks in timings)
        return dict(STAGE_TIMINGS=timings, STAGES=stages, attacks=stages[0])

    def can_use(self, simulator):
        # 最後まで回したアクススパイラルの後隙の間は押せない（`AxeSpiral.END_RECOVERY`）
        return simulator.state.time >= _stamina_state(simulator.state).recovery_until - 1e-9

    def usable_by_waiting(self, simulator):
        return True

    def _stage(self, simulator):
        return self.STAGE_TIMINGS[_combo_state(simulator.state, len(self.STAGES)).index]

    def on_use(self, simulator):
        # 使用が受理された時点で段を進める。attacks_for はこの後に呼ばれる。
        # 直前に押した手がスイングでなければ1段目から（続けて使ったときだけ段が進む）
        combo = _combo_state(simulator.state, len(self.STAGES))
        previous = simulator.state.last_pressed
        if getattr(previous, "name", None) != self.name:
            combo.index = -1
        combo.advance()
        # 段の長さまで次の手を待たせる（発動時間と同じ攻撃速度で縮める）
        length, attacks = self._stage(simulator)
        timing = simulator.timing.for_skill(simulator, self)
        state = simulator.state
        state.busy_until = max(state.busy_until, state.time + length * timing.activation_time / self.cast_time)
        combo.first_hit_time = state.time + timing.use_delay + min(a.at for a in attacks) * timing.activation_time

    def attacks_for(self, simulator):
        return self._stage(simulator)[1]

    def activation_length(self, simulator, timing):
        # 発動は段の終わりまで（ヒットはすべて発動の中。中止すれば残りのヒットは出ない）。霊火+3 は段の終わり
        length, _ = self._stage(simulator)
        return length * timing.activation_time / self.cast_time

    def cancelable_by(self, simulator, activity, other):
        """押してから `CANCEL_MIN_GAP` 秒たてば、段の途中でも別のスキルで中止でき、まだ出ていないヒットは出ない。

        - 段の最初のヒットより前なら通常攻撃キャンセル: スイングのモーション（ヒット・霊火+3・炎魂）は出ずにそのスキルが出る。
          押したことにはなる（`on_use`/`on_cast` は済んでいる）ので、ステータスハーモニーの通常攻撃のスタックは付く
        - ヒットの後でも中止できる（S4双炎型3分320の実測: 2段目のヒットが1つだけでアクススパイラル、3段目のヒットが2つだけで
          4段目）。スイング自身でも、段のヒットが出た後なら次の段へ移れる。霊火+3 はヒットが出ていれば入る（`on_cancel`。仮）
        ローテーションの「押す」は段の終わりまで待つ（`on_use` の `busy_until`）ので、中止するのは interrupt の手だけ。
        """
        elapsed = simulator.state.time - activity.start_time
        if elapsed < self.CANCEL_MIN_GAP - 1e-9:
            return False
        if isinstance(other, BlazingSwing):
            combo = _combo_state(simulator.state, len(self.STAGES))
            return simulator.state.time >= combo.first_hit_time - 1e-9
        return True

    def on_finish(self, simulator):
        gain_frame_energy(simulator, self.FRAME_ENERGY, self)

    def on_cancel(self, simulator, reason):
        # 段のヒットが出た後に中止されたときも霊火は入る（仮）
        combo = _combo_state(simulator.state, len(self.STAGES))
        if simulator.state.time >= combo.first_hit_time - 1e-9:
            gain_frame_energy(simulator, self.FRAME_ENERGY, self)


# ---------------------------------------------------------------------------
# 双炎型で使われる、炎舞でも装備できるマスタースキル
#
# 倍率・固定値は G6・Lv30 の値（固定値は炎舞のスキルと同じく倍率×2000/7）。
# 時間は「ファスト47.99%・攻撃速度76.78%・炎魂0」の実測で、攻撃速度で縮む前の基準時間に
# 戻してある（炎舞のスキルの実測 MEASURED_AT＝1.7698 とは測った攻撃速度が違うので分けてある）。
# ---------------------------------------------------------------------------

# 時刻の比較用（engine/events/event.py と同じ値）
EPSILON = 1e-9

MEASURED_AT_TWIN = 1 + 0.7678


def measured_twin(cast, *hits):
    """実測（発動→次のスキルまでの秒、発動→各ヒットの秒）を
    (基準の発動時間, ヒットの位置の割合) に直す。"""
    return cast * MEASURED_AT_TWIN, tuple(hit / cast for hit in hits)


def _split(ratio, fixed, fractions):
    """合計の倍率・固定値をヒット数で等分した攻撃の並び（等分は仮）。"""
    count = len(fractions)
    return tuple(Attack(at=at, ratio=ratio / count, fixed=fixed / count) for at in fractions)


class TwinRush(GradedSkill, Skill):
    """ツインラッシュ（マスタースキル）

    物理ダメージを与えて霊火を10pt回復する。2スタックまでチャージ可能（チャージ時間18秒）。
    合計ダメージ G0 500%・G6 700%(+2000)。

    実測: 連続して使えない時間（リキャスト）0.5秒、1ヒット目は0.19秒後。
    発動→次のスキルまで（0.45秒）と2ヒット目（0.35秒）は、S4双炎型のオートアシストの6分間の実測2つの手の間隔から
    （攻撃速度の違うほかの4つの実測とも、速度で割り戻すと同じ長さになる。以前の0.68秒は約0.2秒長かった）。
    **1回の発動で2ヒット**（合計を等分）。
    リキャスト0.5秒は攻撃速度では縮まない（リキャスト速度では縮む）が、発動時間より短いので経過には効かない。
    """

    max_targets = 3     # 届く範囲が狭い（かかしの実測で約3体。配置で変わるので、戦闘の条件＝`Target.skill_reach` で変えられる）

    name = "twin_rush"
    skill_type = "mastery"
    recast = 0.5
    max_charges = 2
    charge_time = 18
    is_melee = True
    cast_time, _HITS = measured_twin(0.45, 0.19, 0.35)
    attacks = _split(7.00, 2000, _HITS)

    FRAME_ENERGY = 10

    @classmethod
    def rank_props(cls, grade, level):
        return dict(attacks=_split(*value("twin_rush", grade, level), cls._HITS))

    def on_finish(self, simulator):
        gain_frame_energy(simulator, self.FRAME_ENERGY, self)


# ラースアクスの段ごとの実測（3回続けて押したときの、最初の発動からの秒）。
# (段の開始, ヒット, 次の段の開始（4段目は終了）) から段ごとの発動時間とヒットの位置を作る。
# 段の長さは S4双炎型のオートアシストの6分間の実測2つの手の間隔に合わせてある（攻撃速度の違うほかの4つの実測とも、
# 速度で割り戻すと同じ傾き。オートアシストの判定の遅れ＝平均0.025秒を除いた長さ。以前の3回だけの測定では、2段目→3段目が約0.05秒・4段目の終わりが約0.13秒短かった）。
# **どの段も2ヒット**（1分間の測定。以前の測定の2段目の3・4ヒット目はイラプションと見ている）。
_WRATH_AXE_TIMELINE = (
    (0.00, (0.10, 0.23), 0.34),
    (0.34, (0.42, 0.56), 0.88),
    (0.88, (1.14, 1.30), 1.37),
    (1.37, (1.57, 1.74), 1.91),
)
# 段ごとの合計（G6・Lv30）
_WRATH_AXE_DAMAGE = ((10.08, 2880), (12.5998, 3600), (12.5998, 3600), (15.12, 4320))


def _wrath_axe_stage(start, hits, end, damage):
    cast_time, fractions = measured_twin(end - start, *(hit - start for hit in hits))
    return cast_time, _split(*damage, fractions)


def _wrath_axe_attacks(damage_table):
    first, *rest = (_wrath_axe_stage(*timeline, damage)[1]
                    for timeline, damage in zip(_WRATH_AXE_TIMELINE, damage_table))
    # 1段目の1ヒット目は主対象だけに当たる（かかし5体の実測2つで108回すべて）
    return ((replace(first[0], max_targets=1), *first[1:]), *rest)


# 段ごとの (基準の発動時間, 攻撃の並び)
WRATH_AXE_STAGES = tuple(
    (_wrath_axe_stage(*timeline, damage)[0], attacks)
    for timeline, damage, attacks in zip(_WRATH_AXE_TIMELINE, _WRATH_AXE_DAMAGE, _wrath_axe_attacks(_WRATH_AXE_DAMAGE))
)
# 段ごとの当たる敵の数の上限（かかし5体の実測2つで、2・4段目は毎回5体、1段目の2ヒット目と3段目は毎回3体）
WRATH_AXE_MAX_TARGETS = (3, None, 3, None)


class _WrathAxeChain:
    """ラースアクスの続きの段（BattleState の動的属性。Modifier に可変状態を持たせない規約）。"""

    def __init__(self):
        self.pending = None      # 発動中の段が終わったら押せるようになる段（0始まり）
        self.next_stage = None   # 今押せる段。None なら続けられない
        self.deadline = float("-inf")
        self.first = None        # 1段目を押したラースアクス（リキャストを持つもの）
        self.stage_attacks = None  # 1段目を押したラースアクスのランクの段ごとの攻撃


def _wrath_axe_chain(battle_state):
    chain = getattr(battle_state, "_wrath_axe_chain", None)
    if chain is None:
        chain = _WrathAxeChain()
        battle_state._wrath_axe_chain = chain
    return chain


class WrathAxe(GradedSkill, Skill):
    """ラースアクス（マスタースキル）

    物理ダメージを与える。かつ霊火を85pt消費すれば、各段の攻撃終了後の2秒間に引き続き
    発動が可能。4段まで発動できる。リキャスト20秒。

    これは1段目で、装備するのはこれだけ。2〜4段目は `WRATH_AXE_FOLLOW_UPS` で、
    `wrath_axe_follow_up` が返すものを押す（ローテーションの手順 `("wrath_axe",)`）。

    - 霊火は**1段目でだけ**減る（実測）。1段目の時点で85以上あれば自動で払い、
      払えたときだけ続きの段を押せる（85に届かなければ1段目だけ出る。仮）
    - 「各段の攻撃終了後の2秒間」は段の発動時間が明けてから2秒（`FOLLOW_UP_WINDOW`）
    - **リキャストは4段目を押した時点から入る**（続きを押さなければ、受付時間が過ぎた時点から。どちらもゲーム内で確認。霊火が足りず
      続きを押せないときは1段目から——仮）。連続技の途中は使えず、残りも減らない（`RecastManager.hold`）。オートアシストの6分間の
      実測2つで、明けてすぐ押した48回のうち31回が、この形で明けてから0〜0.25秒にそろう（1段目からでは1回）
    - 1つの段の中のヒットはその段の合計を等分している（仮）。段の発動時間・ヒットの位置は
      実測で、攻撃速度で縮む（仮。炎魂0の1件しか測っていない）
    - ランク・レベル（段ごとの値 `STAGE_ATTACKS`）は装備する1段目が持ち、続きの段は1段目のものを使う
    - ランクで変わるのは倍率だけで、リキャスト20秒はどのランクも同じ（ゲーム内で確認）
    """

    # 1段目（2ヒット目）と3段目の上限。配置で変わるので、戦闘の条件＝`Target.skill_reach` で変えられる
    max_targets = WRATH_AXE_MAX_TARGETS[0]

    name = "wrath_axe"
    skill_type = "mastery"
    recast = 20
    is_melee = True
    STAGE = 0
    cast_time, attacks = WRATH_AXE_STAGES[0]
    STAGE_ATTACKS = _wrath_axe_attacks(_WRATH_AXE_DAMAGE)

    FRAME_ENERGY_COST = 85
    FOLLOW_UP_WINDOW = 2.0

    @classmethod
    def rank_props(cls, grade, level):
        stages = _wrath_axe_attacks([
            value(key, grade, level) for key in ("wrath_axe_1", "wrath_axe_2", "wrath_axe_2", "wrath_axe_4")
        ])
        return dict(STAGE_ATTACKS=stages, attacks=stages[0])

    def on_use(self, simulator):
        chain = _wrath_axe_chain(simulator.state)
        chain.next_stage = None
        chain.pending = None
        if self.STAGE == 0:
            chain.stage_attacks = self.STAGE_ATTACKS
            chain.first = self
            energy = simulator.state.resources.get("frame_energy")
            if energy.current < self.FRAME_ENERGY_COST:
                return
            simulator.spend_resource("frame_energy", self.FRAME_ENERGY_COST, source=self)
        if self.STAGE + 1 < len(WRATH_AXE_STAGES):
            chain.pending = self.STAGE + 1
            simulator.state.recasts.hold(chain.first, simulator.state.time)
        else:
            simulator.state.recasts.release(chain.first, simulator.state.time)

    def on_finish(self, simulator):
        # 発動時間が明けた（＝段の攻撃が終わった）ところから2秒、次の段を押せる
        chain = _wrath_axe_chain(simulator.state)
        chain.next_stage, chain.pending = chain.pending, None
        chain.deadline = simulator.state.time + self.FOLLOW_UP_WINDOW
        if chain.next_stage is not None:
            simulator.state.recasts.hold(chain.first, simulator.state.time, chain.deadline)


class WrathAxeStage(WrathAxe):
    """ラースアクスの2〜4段目（装備しない。`wrath_axe_follow_up` が返す）。"""

    recast = 0

    def attacks_for(self, simulator):
        stage_attacks = _wrath_axe_chain(simulator.state).stage_attacks
        return self.attacks if stage_attacks is None else stage_attacks[self.STAGE]

    def can_use(self, simulator):
        chain = _wrath_axe_chain(simulator.state)
        return (
            chain.next_stage == self.STAGE
            and simulator.state.time <= chain.deadline + EPSILON
        )


def _wrath_axe_follow_up_class(index):
    cast_time, attacks = WRATH_AXE_STAGES[index]
    return type(
        f"WrathAxeStage{index + 1}",
        (WrathAxeStage,),
        {
            "__doc__": f"ラースアクスの{index + 1}段目。",
            "name": f"wrath_axe_{index + 1}",
            "STAGE": index,
            "cast_time": cast_time,
            "attacks": attacks,
            "max_targets": WRATH_AXE_MAX_TARGETS[index],
        },
    )


WRATH_AXE_FOLLOW_UPS = tuple(
    _wrath_axe_follow_up_class(i) for i in range(1, len(WRATH_AXE_STAGES))
)


def wrath_axe_follow_up(battle_state):
    """今押せるラースアクスの続きの段（新しいインスタンス）。押せなければ None。"""
    chain = _wrath_axe_chain(battle_state)
    if chain.next_stage is None or battle_state.time > chain.deadline + EPSILON:
        return None
    return WRATH_AXE_FOLLOW_UPS[chain.next_stage - 1]()


class _StaminaState:
    def __init__(self):
        self.regen_from = 0.0   # この時刻から回復が進む（最後の消費から STAMINA_REGEN_DELAY 後）
        self.blocked = False    # アクススパイラルの使用から終わりまで回復しない
        self.recovery_until = float("-inf")  # アクススパイラルの後隙。この時刻まで通常攻撃を押せない


def _stamina_state(battle_state):
    state = getattr(battle_state, "_stamina_state", None)
    if state is None:
        state = _StaminaState()
        battle_state._stamina_state = state
    return state


# スタミナの回復。ゲームのステータスの「戦闘時のスタミナ回復率 185」が1秒あたりの回復量と
# 一致し、最後の消費から0.30秒後に回復が始まる（実測）。読むときに遅延で進める（イベントを足さない）。
# アクススパイラルは使用から終わりまで回復を止め、終わりから `AXE_SPIRAL_REGEN_RESTART` 後に再開する（こちらが優先）。
STAMINA_REGEN_PER_SECOND = 185
STAMINA_REGEN_DELAY = 0.30
# アクススパイラルを使ってから終わるまでは回復せず、終わってからこの秒数の後に回復が始まる（S4双炎型の3分間の実測。
# Axe Wind Block Stamina Regen のバフが使用の時点から最後のヒットの0.08秒後（21回の中央値）まで付いている）
AXE_SPIRAL_REGEN_RESTART = 0.08


def stamina_regen_per_second(character):
    """1秒あたりのスタミナ回復量。因子ノードの `STAMINA_REGEN_BONUS`（心相儀の瞬間ブレス）を足す。"""
    bonus = sum(getattr(m, "STAMINA_REGEN_BONUS", 0) for m in character.factor_modifiers or ())
    return STAMINA_REGEN_PER_SECOND + bonus


def regenerate_stamina(simulator):
    """前回からの経過時間ぶんスタミナを回復する（スタミナを読む前に呼ぶ）。"""
    state = _stamina_state(simulator.state)
    if state.blocked:
        return
    now = simulator.state.time
    elapsed = now - state.regen_from
    if elapsed <= 0:
        return
    state.regen_from = now
    stamina = simulator.state.resources.get("stamina")
    if stamina.current < stamina.maximum:
        simulator.gain_resource("stamina", elapsed * stamina_regen_per_second(simulator.character))


def spend_stamina(simulator, amount, source):
    """スタミナを払う（回復は STAMINA_REGEN_DELAY 秒止まる）。"""
    regenerate_stamina(simulator)   # それまでの回復を先に確定させる
    simulator.spend_resource("stamina", amount, source=source)
    _stamina_state(simulator.state).regen_from = simulator.state.time + STAMINA_REGEN_DELAY


class AxeSpiral(GradedSkill, Skill):
    """アクススパイラル（マスタースキル）

    物理ダメージを与えるが、回転するたびスタミナを260pt消費する。スキル発動中に再タップすると
    発動を終了する（既定の SelfUsePolicy.CANCEL）。リキャスト5秒。

    実測（最大スタミナ1200）: 発動から1ヒット目まで0.43秒（S4 の実測では基準0.567秒。`cast_time`）、8ヒットが約0.115秒間隔
    （ヒットの表示は0.0806秒刻みなので、間隔の揺れは表示のずれと見て等間隔にした）、
    スタミナの消費は4回で160余り、最後のヒットの時点で次のスキルを使えた。
    ヒットの間隔の基準の長さは、S4双炎型の3分間の実測（14〜18ヒットの継続18回。攻撃速度はステータスの値と一致）から
    0.1975秒（÷(1＋攻撃速度)）。8ヒットの測定から出した 0.2032秒は約3%長く、多くの継続で最後の1ヒットが出なかった。
    ここから**1回転＝2ヒット**で、**回転の1ヒット目で**260払う（使用時に払うと、1ヒット目までの
    0.43秒の間に回復が始まって余りが160にならない。回転の間隔0.23〜0.25秒は回復が始まる0.30秒より短い）。
    次の回転を払えるかは前の回転の2ヒット目で確かめ、払えなければそのヒットで継続が終わる。
    使えるのはスタミナが260以上あるとき（`can_use`）。

    - 1ヒットは説明の「ダメージ（1回）」（G6 307.99%+880・G3 264%+880）そのまま。S4双炎型の3分間の実測（G3・特異点X1。
      会心でないもの103件）で、計算との比の中央値が 1.016（ほかのスキルと同じずれ）。**特異点X2 を着けていると 4/7 倍**
      （`SingularityX2.AXE_SPIRAL_HIT_SHARE`。X2 を着けた測定の1ヒット237件とイラプションから。以前はここで常に 4/7 にしていた）
    - 1ヒット目までの時間・間隔は攻撃速度で縮む（仮。バーニングラッシュと同じく
      `channel_uses_attack_speed`）
    - スタミナの回復は毎秒 `STAMINA_REGEN_PER_SECOND`。使用から終わりまでは回復せず、終わってから
      `AXE_SPIRAL_REGEN_RESTART` 後に始まる（S4双炎型の3分間の実測。以前は最後の消費から `STAMINA_REGEN_DELAY` 後で、
      終わりからは約0.2秒遅かった）
    """

    name = "axe_spiral"
    skill_type = "mastery"
    recast = 5
    is_melee = True
    # 使用→1ヒット目（基準時間）。S4双炎型の2つの3分間の実測（スタミナ回復停止のバフ Axe Wind Block Stamina Regen の付いた時刻を
    # 使用とした35回）の中央値。実時間で 0.25〜0.37秒。以前の 0.43秒×1.7678 は約1.34倍長かった
    cast_time = 0.567

    channel = True
    channel_interval = 0.1975
    channel_uses_attack_speed = True
    # 時間では切れない。払えなくなった時点で on_channel_tick が期限を今にする

    # 1ヒット＝説明の倍率・固定値（G6 307.99%+880）。特異点X2 を着けていると 4/7 倍（因子の側で掛ける）
    attacks = (Attack(delay=0, ratio=3.0799, fixed=880),)
    channel_attacks = attacks

    STAMINA_COST = 260
    HITS_PER_SPIN = 2

    # 最後まで回したとき、最後のヒットから通常攻撃を押せるまで（基準時間。攻撃速度で縮む）。S4双炎型のオートアシストの
    # 6分間の実測4つで、アクススパイラル→通常攻撃は計算より 0.083秒 ±0.006 遅かった（67回）。中止できるスキルは待たない
    END_RECOVERY = 0.22

    # 中止できるスキルの種別（`cancelable_by`）
    CANCELED_BY = ("mastery", "special", "ultimate")
    channel_cancel_restricted = True

    @classmethod
    def rank_props(cls, grade, level):
        ratio, fixed = value("axe_spiral", grade, level)
        attacks = (Attack(delay=0, ratio=ratio, fixed=fixed),)
        return dict(attacks=attacks, channel_attacks=attacks)

    def stamina_cost(self, simulator):
        # S4 の特異点X2（スタミナ消費-50%）は因子の `AXE_SPIRAL_STAMINA_RATE`。S3 では1。
        # 戦闘中に変わる倍率（双炎型の真実X2「次のアクススパイラルのコスト-50%」）は因子の
        # `axe_spiral_stamina_rate(simulator)` で掛ける
        rate = factor_product(simulator.character, "AXE_SPIRAL_STAMINA_RATE")
        for factor in simulator.character.factors or ():
            hook = getattr(factor, "axe_spiral_stamina_rate", None)
            if hook is not None:
                rate *= hook(simulator)
        return self.STAMINA_COST * rate

    def can_use(self, simulator):
        regenerate_stamina(simulator)
        return simulator.state.resources.get("stamina").current >= self.stamina_cost(simulator)

    def usable_by_waiting(self, simulator):
        # スタミナは回復するので、上限で払える量なら待てば払える
        stamina = simulator.state.resources.get("stamina")
        return (self.stamina_cost(simulator) <= stamina.maximum
                and stamina_regen_per_second(simulator.character) > 0)

    def cancelable_by(self, simulator, activity, other):
        """ほかのマスタースキル・特殊攻撃・究極スキルを使えば、1ヒット目より前（発動中）でも回転中でも中止してそちらを出せる。

        通常攻撃・イマジン・同じアクススパイラルでは中止できない（ゲーム内で確認）。回転中も同じ条件なのは
        `channel_cancel_restricted`。派生中のクリムゾンブロウは特殊攻撃のボタン。
        ほかのスキルで中止でき、ヒットが無くても双炎ランクは獲得する（ゲーム内で確認）。S4双炎型の3分間の実測2つにも、
        スタミナ回復停止のバフ（使用）が付いたのにヒットが1つも出ないアクススパイラルが計7回ある。使用は済んでいるので双炎ランクは獲得する（`FormlessRank.on_cast`）。
        1ヒット目より前に止めればスタミナは払わない（払うのは `on_finish`。ゲーム内で確認）。
        ローテーションでは双炎型の手順 `("axe_tap",)`（`scenarios/twin_striker_formless.axe_tap`）が使う。
        """
        return other.skill_type in self.CANCELED_BY and not isinstance(other, AxeSpiral)

    def on_use(self, simulator):
        # 使用から終わりまでスタミナは回復しない（`AXE_SPIRAL_REGEN_RESTART`）
        regenerate_stamina(simulator)
        _stamina_state(simulator.state).blocked = True

    def _restart_regen(self, simulator):
        state = _stamina_state(simulator.state)
        state.blocked = False
        state.regen_from = simulator.state.time + AXE_SPIRAL_REGEN_RESTART

    def on_cancel(self, simulator, reason):
        self._restart_regen(simulator)

    def on_channel_end(self, simulator):
        self._restart_regen(simulator)
        _stamina_state(simulator.state).recovery_until = simulator.state.time + simulator.timing.by_attack_speed(
            simulator, self, self.END_RECOVERY,
        )

    def on_finish(self, simulator):
        # 1回転目の1ヒット目（can_use で払えることを確かめてあり、回復は減らさない）
        spend_stamina(simulator, self.stamina_cost(simulator), self)

    def on_channel_tick(self, simulator, index):
        # index 0 は2ヒット目（1ヒット目は発動の終了で出る）
        state = simulator.state
        hit = index + 2
        if hit % self.HITS_PER_SPIN == 1:
            # 回転の1ヒット目。前の回転の終わりで払えることを確かめてある
            spend_stamina(simulator, self.stamina_cost(simulator), self)
            return
        # 回転の終わり。次の回転を払えなければこのヒットで終える
        regenerate_stamina(simulator)
        if state.resources.get("stamina").current < self.stamina_cost(simulator):
            state.activity.end_time = state.time


# イグニッション・バーニングギアの発動時間（基準時間。攻撃速度で縮む）。実測は
# 攻撃速度76.78%で0.38秒・22.49%で0.5秒で、それぞれ割り戻すと0.672/0.612秒と少しずれるので、
# 2件の実時間の二乗誤差が最小になる値にした（予測 0.357/0.516秒）。
BUFF_SKILL_CAST_TIME = 0.632


class BurningGear(GradedSkill, Skill):
    """バーニングギア（マスタースキル）

    クラススキルのリキャストが加速され、ファストがアップする。持続15秒・リキャスト45秒。

    - 「クラススキル」はイマジン以外のジョブのスキルすべてとしている（仮）
    - ファスト+9.8%(+520) はイグニッションの会心と同じ形で、生のファスト+520 と
      ファスト+9.8%（`fast_bonus`。換算の後に足され、攻撃/詠唱速度にも届く）
    - 発動時間はイグニッションと同じ（`BUFF_SKILL_CAST_TIME`。攻撃速度で縮む）
    - バフは**発動の終わりに付く**（`on_finish`。以前は使用の時点で、実測より約0.4秒早く付いて早く切れていた）
    """

    name = "burning_gear"
    skill_type = "mastery"
    duration = 15
    recast = 45
    cast_time = BUFF_SKILL_CAST_TIME

    RECAST_SPEED = 0.168
    FAST_RAW = 520
    FAST = 0.098

    @classmethod
    def rank_props(cls, grade, level):
        fast, fast_raw = value("gear_fast", grade, level)
        return dict(RECAST_SPEED=GEAR_RECAST_SPEED[grade], FAST=fast, FAST_RAW=fast_raw)

    class Buff(Modifier):
        def __init__(self, gear=None):
            gear = gear if gear is not None else BurningGear
            self.recast_speed = gear.RECAST_SPEED
            self.fast_raw = gear.FAST_RAW
            self.fast = gear.FAST

        def modify_active_raw(self, context):
            context.working_stat.fast_raw += self.fast_raw
            context.working_stat.fast_bonus += self.fast

        def modify_active_final(self, context):
            # ロールスキル（双炎型のエネルギー回流）はクラススキルではない
            if context.skill.skill_type not in (None, "imagine", "role"):
                context.final_stat.recast_speed += self.recast_speed

    def on_finish(self, simulator):
        # バフは発動の終わりに付き、そこから効果時間（S4 の6つの3分間の実測で、Wasteland's End は発動の終わりから
        # 炎舞 15.0秒・双炎型 20.5秒＝燃焼加速の延長込み）。重ならない（効果時間の更新）
        simulator.buff_manager.refresh(self.Buff(self), self.duration)
        # 発動の終わりに起きるアビリティの効果（双炎型のクリムゾンブロウへの派生）
        for ability in simulator.character.abilities or ():
            hook = getattr(ability, "on_burning_gear_finish", None)
            if hook is not None:
                hook(simulator)
