from dataclasses import dataclass, field
from abc import ABC, abstractmethod

from game_data.skills.skill import (
    Attack, Execution, SelfUsePolicy, Skill, uses_hit_fractions,
)
from engine.battle.active_modifier import ActiveModifier
from engine.battle.activity import Activity, ActivityKind
from engine.modifier_sources import gather_hook_modifiers, gather_modifiers


EPSILON = 1e-9


@dataclass(order=True, kw_only=True)
class Event(ABC):
    time: float
    priority: int = field(default=0, compare=True)

    @abstractmethod
    def execute(self, simulator):
        raise NotImplementedError


@dataclass(order=True)
class AttackEvent(Event):
    skill: Skill = field(compare=False)
    attack: Attack = field(compare=False)
    # 発動の開始で予約したヒットの発動（Activity）。発動中に中止された（通常攻撃キャンセル）なら出ない
    activity: Activity | None = field(default=None, compare=False)

    def execute(self, simulator):
        if self.activity is not None and self.activity.cancelled_in_cast:
            return
        if not self.skill.hit_is_live(simulator, self.attack):
            return
        simulator.attack_resolver.resolve(
            simulator,
            self.skill,
            self.attack,
        )


def schedule_attacks(simulator, skill, attacks, timing, offset=0.0, start=None, activity=None):
    """攻撃発生 → 命中の遅延を乗せて AttackEvent を予約する。

    Attack.delay は「攻撃発生から」のオフセット（多段ヒットの間隔）で、
    skill.hit_delay はスキル全体の「攻撃発生 → 命中」の遅延。

    `offset` は発動効果（free=True）で使う。通常の使用では発動時間ぶん遅れてから
    攻撃が発生する（ActivationFinishEvent）が、free=True は占有機構を迂回するため
    発動時間の経過を待たない。モーションの長さを持つ派生スキル（クリムゾンインパクト）
    のために、占有は作らないまま**発動時間ぶんの遅れだけ**を乗せる口。

    `start` は発動の開始時刻で、ヒットの位置を割合（Attack.at）で持つ攻撃は
    `start + at × 発動時間` に命中する。`activity` を渡すと、その発動が発動中に中止されたら
    ヒットを捨てる（`Skill.cancelable_by`）。
    """
    for attack in attacks:
        if attack.at is not None:
            base = simulator.state.time if start is None else start
            time = base + attack.at * timing.activation_time
        else:
            time = simulator.state.time + offset + timing.hit_delay + attack.delay
        simulator.schedule(
            AttackEvent(
                time=time,
                skill=skill,
                attack=attack,
                activity=activity,
            )
        )


def start_activation(simulator, skill, timing):
    """発動 / 詠唱を開始する。

    発動時間/詠唱時間が 0 のスキルは、イベントを挟まずそのまま終了まで進める。
    同じ時刻に「発動中の Activity」が残ってしまい、後続のスキル使用を誤ってブロックする
    のを防ぐため（現状ほぼ全てのスキルが発動時間 0）。
    """
    state = simulator.state
    kind = (
        ActivityKind.CHANT
        if skill.execution is Execution.CHANT
        else ActivityKind.CAST
    )
    # 発動の長さ（既定は発動時間。ブレイズスイングは段の長さ。`Skill.activation_length`）
    end_time = state.time + skill.activation_length(simulator, timing)
    activity = simulator.activity_manager.start(skill, kind, end_time)

    skill.on_activate(simulator)

    # ヒットの位置を発動時間の割合で持つスキルは、発動の開始を基準に全ヒットを予約する
    # （発動の途中でヒットするので、終了を待つと間に合わない）
    if uses_hit_fractions(skill):
        schedule_attacks(
            simulator, skill, skill.attacks_for(simulator), timing, start=state.time,
            activity=activity,
        )

    if timing.activation_time <= EPSILON:
        finish_activation(simulator, skill, activity, timing)
        return

    simulator.schedule(
        ActivationFinishEvent(
            time=end_time,
            skill=skill,
            activity=activity,
        )
    )


def finish_activation(simulator, skill, activity, timing):
    """発動の終了 / 詠唱の完了。この瞬間に攻撃が発生する。"""
    state = simulator.state

    skill.on_finish(simulator)
    if not uses_hit_fractions(skill):
        schedule_attacks(simulator, skill, skill.attacks_for(simulator), timing)

    if not skill.channel:
        simulator.activity_manager.finish(activity)
        return

    # 発動の継続へ移行する
    # 最初の攻撃だけの遅れ（Skill.channel_first_delay）。最初の窓も同じだけ延ばすので、
    # 窓が買う攻撃の数は変わらない
    first_delay = timing.channel_first_delay
    end_time = (
        None
        if timing.channel_duration is None
        else state.time + timing.channel_duration + first_delay
    )
    simulator.activity_manager.switch(activity, ActivityKind.CHANNEL, end_time)

    if timing.channel_interval <= EPSILON:
        # 間隔が未設定だと無限ループになるため、継続はさせない
        simulator.activity_manager.finish(activity)
        return

    simulator.schedule(
        ChannelTickEvent(
            time=state.time + timing.channel_interval + first_delay,
            skill=skill,
            activity=activity,
            index=0,
        )
    )


def channel_blocks(simulator, skill):
    """実行中の発動の継続が、`skill` では中止できないものか（`Skill.channel_cancel_restricted`。同じスキルは `self_use` に従う）。"""
    activity = simulator.state.activity
    return (
        activity is not None and activity.kind is ActivityKind.CHANNEL
        and activity.skill.channel_cancel_restricted
        and type(activity.skill) is not type(skill)
        and not activity.skill.cancelable_by(simulator, activity, skill)
    )


@dataclass(order=True)
class SkillUseEvent(Event):
    """スキルの使用。リキャスト/コストを確認し、発動または詠唱を開始する。"""
    skill: Skill = field(compare=False)
    # True の場合、リキャスト/コスト/実行中の占有を全て無視して発動する
    # （発動効果=proc などの「追加効果」用。継続発動を中断してしまわないよう、
    #   占有機構そのものを迂回して攻撃だけを発生させる）
    free: bool = field(default=False, compare=False)
    # 使用が受理されたとき（リキャスト・使用条件・コストを満たしたとき）に引数なしで呼ぶ。
    # ローテーションの手が実際に出たかを調べるためのもの（scenarios/rotation_script.py）
    on_accepted: object = field(default=None, compare=False)

    def execute(self, simulator):
        state = simulator.state
        timing = simulator.timing.for_skill(simulator, self.skill)

        if self.free:
            self._dispatch(simulator)
            self.skill.on_finish(simulator)
            schedule_attacks(
                simulator, self.skill, self.skill.attacks_for(simulator), timing,
                offset=timing.activation_time,
            )
            return

        if self.skill.derived_ready(simulator):
            self._press_derived(simulator)
            return

        proceed, interrupts = self._resolve_activity(simulator)
        if not proceed:
            return

        if not state.recasts.ready(self.skill, state.time):
            if simulator.debug_log is not None:
                simulator.debug_log.log_skill_use_blocked(
                    state.time,
                    self.skill,
                    state.recasts.remaining(self.skill, state.time),
                    reason="recast",
                )
            return
        if not self.skill.can_use(simulator):
            # リキャストもコストも足りているが、スキル固有の条件を満たしていない
            # （例: BurningRush は現在HPが最大HPの50%未満だと発動できない）
            if simulator.debug_log is not None:
                simulator.debug_log.log_skill_use_blocked(
                    state.time, self.skill, 0, reason="condition",
                )
            return

        costs = self.skill.costs_for(simulator)
        if not state.resources.can_pay(costs):
            if simulator.debug_log is not None:
                simulator.debug_log.log_skill_use_blocked(
                    state.time, self.skill, 0, reason="cost",
                )
            return

        # 詠唱中/発動の継続中に別スキルを使ったときは、使用が受理できると分かってから中止する
        # （リキャスト中・コスト不足で出ないスキルを押しても、実行中のものは止まらない）
        if interrupts:
            simulator.activity_manager.cancel(simulator, "other_skill")
        if self.on_accepted is not None:
            self.on_accepted()

        for cost in costs:
            simulator.spend_resource(cost.resource, cost.amount, source=self.skill)
        # リキャストは「発動/詠唱が始まった瞬間」から計るが、使用の受理と発動開始の間に
        # あるのは use_delay だけで分岐しないため、ここで開始してよい。
        state.recasts.start(self.skill, state.time)

        # 発動/詠唱が終わるまで他の操作は禁止
        state.busy_until = state.time + timing.busy_time

        self._dispatch(simulator)
        # on_use の中では直前に押した手が読める（ブレイズスイングの段）。書くのは呼んだ後
        state.last_pressed = self.skill

        if timing.use_delay <= EPSILON:
            start_activation(simulator, self.skill, timing)
            return

        simulator.schedule(
            ActivationStartEvent(
                time=state.time + timing.use_delay,
                skill=self.skill,
            )
        )

    def _press_derived(self, simulator):
        """ボタンが派生スキルに変わっているので先に派生スキルを出し、出せるようになったら元のスキルを押し直す。"""
        state = simulator.state
        if state.busy_until > state.time + EPSILON:
            activity = state.activity
            if not (activity is not None and activity.kind is ActivityKind.CAST
                    and activity.skill.cancelable_by(simulator, activity, self.skill)):
                return
        again = self.skill.press_derived(simulator)
        if self.on_accepted is not None:
            self.on_accepted()
        if again is None:
            return
        state.busy_until = again
        simulator.schedule(SkillUseEvent(time=again, skill=self.skill))

    def _dispatch(self, simulator):
        state = simulator.state
        if simulator.debug_log is not None:
            simulator.debug_log.log_skill_use(state.time, self.skill, state)
        self.skill.on_use(simulator)
        for modifier in gather_hook_modifiers(simulator.character, self.skill, state, "on_cast"):
            modifier.on_cast(self.skill, simulator)

    def _resolve_activity(self, simulator):
        """実行中のものとの兼ね合いを解決する。`(続行してよいか, 実行中のものを中止するか)` を返す。

        - 発動中（継続なし）は「他の操作は禁止」なので、何を使おうとしてもブロックされる。
          ただし発動中のスキルが `cancelable_by` で許す間は、別のスキルの使用が受理できるときだけ
          発動を中止してそちらを出す（通常攻撃キャンセル）。
        - 詠唱中/発動の継続中に別スキルを使うと、実行中のものは中止される。ただし中止は
          **使用が受理された（リキャスト・使用条件・コストを満たした）ときだけ**で、ここでは
          中止せずに呼び出し側へ任せる。出ないスキルを押して止まると、霊火の足りない
          バーニングクロスがラッシュを止めるボタンとして使えてしまう（ゲームではできない）。
        - 詠唱中/発動の継続中に同じスキルを使うと、skill.self_use に従う
          （CANCEL なら中止だけして新しい使用は行わない）。
        """
        state = simulator.state
        activity = state.activity
        if activity is None:
            # 使用は受理済みだが、まだ発動が始まっていない（use_delay の最中）
            if state.busy_until > state.time + EPSILON:
                if simulator.debug_log is not None:
                    simulator.debug_log.log_skill_use_blocked(
                        state.time, self.skill, state.busy_until - state.time,
                        reason="use_delay",
                    )
                return False, False
            return True, False

        if activity.kind is ActivityKind.CAST:
            # 同じスキルでも、発動中のスキルが許せば中止して出す（ブレイズスイングの次の段）
            if activity.skill.cancelable_by(simulator, activity, self.skill):
                return True, True
            if simulator.debug_log is not None:
                simulator.debug_log.log_skill_use_blocked(
                    state.time, self.skill, max(0, state.busy_until - state.time),
                    reason="casting",
                )
            return False, False

        if type(activity.skill) is type(self.skill):
            if self.skill.self_use is SelfUsePolicy.BLOCK:
                if simulator.debug_log is not None:
                    simulator.debug_log.log_skill_use_blocked(
                        state.time, self.skill, 0, reason="self_use_block",
                    )
                return False, False
            simulator.activity_manager.cancel(simulator, "self_use")
            return False, False

        if channel_blocks(simulator, self.skill):
            if simulator.debug_log is not None:
                simulator.debug_log.log_skill_use_blocked(state.time, self.skill, 0, reason="casting")
            return False, False

        return True, True


@dataclass(order=True)
class ActivationStartEvent(Event):
    """使用 → 発動/詠唱の開始（use_delay の経過後）。"""
    skill: Skill = field(compare=False)

    def execute(self, simulator):
        start_activation(
            simulator,
            self.skill,
            simulator.timing.for_skill(simulator, self.skill),
        )


@dataclass(order=True)
class ActivationFinishEvent(Event):
    """発動の終了 / 詠唱の完了。"""
    skill: Skill = field(compare=False)
    activity: Activity = field(compare=False)

    def execute(self, simulator):
        # 中止済み（詠唱の中止など）なら攻撃は発生しない
        if not simulator.activity_manager.is_current(self.activity):
            return

        finish_activation(
            simulator,
            self.skill,
            self.activity,
            simulator.timing.for_skill(simulator, self.skill),
        )


@dataclass(order=True)
class ChannelTickEvent(Event):
    """発動の継続によって、ある間隔で発生する攻撃。"""
    skill: Skill = field(compare=False)
    activity: Activity = field(compare=False)
    index: int = field(default=0, compare=False)

    def execute(self, simulator):
        if not simulator.activity_manager.is_current(self.activity):
            return

        state = simulator.state
        # 期限ちょうどの tick は「まだ期限内」として扱う（EPSILON を足す）。
        # 支払いが買う窓がダメージの間隔の整数倍だと tick が必ず期限に一致するので、
        # ここを厳密比較にすると浮動小数の誤差で1tick早く切れてしまう。
        if (
            self.activity.end_time is not None
            and state.time > self.activity.end_time + EPSILON
        ):
            self._end(simulator)
            return

        timing = simulator.timing.for_skill(simulator, self.skill)

        # 継続を打ち切りたいスキルは、このフックの中で Activity.end_time を
        # 縮める/伸ばさないことで表す（BurningRush の「支払い済みの期限」）。
        # 組んだ SkillTiming はフックが読めるように渡しておく（間で状態は変わらない）
        self.activity.tick_timing = (state.time, timing)
        self.skill.on_channel_tick(simulator, self.index)
        self.activity.tick_timing = None
        schedule_attacks(simulator, self.skill, self.skill.channel_attacks, timing)

        if timing.channel_interval <= EPSILON:
            # 間隔が未設定なら無限ループになるため、1tickで打ち切る
            self._end(simulator)
            return

        next_time = state.time + timing.channel_interval
        if self.activity.end_time is not None and next_time > self.activity.end_time + EPSILON:
            self._end(simulator)
            return

        simulator.schedule(
            ChannelTickEvent(
                time=next_time,
                skill=self.skill,
                activity=self.activity,
                index=self.index + 1,
            )
        )

    def _end(self, simulator):
        """継続が自然に終わった（中止ではない）。`Skill.on_channel_end` を呼ぶ。"""
        simulator.activity_manager.finish(self.activity)
        self.skill.on_channel_end(simulator)


@dataclass(slots=True)
class AttackResult:
    time: float

    skill: Skill
    attack: Attack

    damage: float

    critical: bool
    lucky: bool

    # `damage`（1体ぶん）のうち幸運の一撃の部分。複数の敵に当たったとき、ここだけは減衰しない（`AttackResolver.resolve`）
    luck_damage: float = 0.0
    # 複数の敵に当たったときの、幸運の一撃の部分の全員ぶんの合計（`damage` のうち）。1体・対象なしは None
    luck_total: float | None = None

    # 複数の敵に当たったときの敵ごとのダメージ（生きている先頭から。`damage` はその合計）。
    # 対象のモデルが無い・1体だけのときは None
    target_damages: list | None = None
    # その敵の番号（`TargetState.hps` の位置。`target_damages` と同じ並び）。1体・対象なしは None
    target_indices: list | None = None

    @property
    def primary_damage(self):
        """主対象へのダメージ（1体・対象なしなら `damage`）。"""
        return self.target_damages[0] if self.target_damages else self.damage


@dataclass(order=True)
class BuffExpireEvent(Event):
    active_modifier: ActiveModifier = field(compare=False)

    def execute(self, simulator):
        simulator.buff_manager.remove(
            self.active_modifier
        )


@dataclass(order=True)
class PeriodicEvent(Event):
    """一定間隔で `callback(simulator)` を呼び続けるイベント。

    「N秒ごとに〜」という、スキルの実行とは無関係な周期を持つ効果のために用意した汎用の
    イベント（実例: 因子「ツインストライカーX6/X10」の虚妄エネルギー生成）。

    `callback` が False を返すと止まる。加えて**キューに他のイベントが残っている間だけ**
    自分を積み直す——`Simulator.run` はキューが空になるまで回り続けるので、無条件に
    積み直すと戦闘が永久に終わらなくなる。
    """

    interval: float = field(compare=False)
    callback: object = field(compare=False)

    def execute(self, simulator):
        if self.callback(simulator) is False:
            return
        if simulator.events.empty():
            return
        simulator.schedule(
            PeriodicEvent(
                time=self.time + self.interval,
                interval=self.interval,
                callback=self.callback,
            )
        )
