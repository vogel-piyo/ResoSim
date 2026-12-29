from dataclasses import dataclass, field

from engine.actions import Action, Guard
from engine.events.event import Event


EPSILON = 1e-9

# 中止できない発動の継続が終わるのを確かめる間隔（秒）
CHANNEL_POLL = 0.05

# 戦闘時間の無い実行で周回を繰り返す上限。
# 際限なく回すと、キューが空にならず戦闘が終わらない
CYCLE_REPEATS = 30

# 1周に時間がかからない周（全部の手が空振りした周）がこの回数続いたら、次の周まで `EMPTY_LAP_POLL` 秒あける
# （同じ時刻のまま回り続けて、時間が進まなくなるのを防ぐ）
EMPTY_LAP_LIMIT = 30
EMPTY_LAP_POLL = 0.05


class Rotation(Action):
    """アクションを順に実行する。

    発動時間/詠唱時間は実行時のステータス（バフによる速度上昇など）で変わるため、
    全アクションの時刻を先に確定させることはできない。RotationStepEvent で1手ずつ、
    「キャラクターが操作可能になった時点」で次のアクションを決める。

    `cycle` は `actions` の後に繰り返す周回。戦闘時間があれば（`Simulator.battle_continues`）打ち切られるまで
    回り続け、無ければ `repeats` 周で終わる。手の番号（index）は周をまたいで増え続ける。
    """

    def __init__(self, actions, cycle=(), repeats=CYCLE_REPEATS):
        self.actions = list(actions)
        self.cycle = list(cycle)
        self.repeats = repeats

    def action(self, index):
        opening = len(self.actions)
        if index < opening:
            return self.actions[index]
        return self.cycle[(index - opening) % len(self.cycle)]

    def has(self, index, simulator):
        """`index` 番目の手があるか（無ければローテーションはそこで終わる）。"""
        opening = len(self.actions)
        if index < opening:
            return True
        if not self.cycle:
            return False
        return (index - opening) // len(self.cycle) < self.repeats or simulator.battle_continues()

    def starts_lap(self, index):
        opening = len(self.actions)
        return bool(self.cycle) and index >= opening and (index - opening) % len(self.cycle) == 0

    def schedule(self, simulator, now):
        self.schedule_step(simulator, 0, now)
        return now

    def schedule_step(self, simulator, index, time):
        """`index` 番目の手へ進む（手が尽きていれば何もしない）。"""
        if not self.has(index, simulator):
            return
        if self.starts_lap(index):
            laps = getattr(simulator.state, "rotation_laps", None)
            if laps is None:
                laps = simulator.state.rotation_laps = _Laps()
            laps.empty = laps.empty + 1 if laps.started == time else 0
            if laps.empty >= EMPTY_LAP_LIMIT:
                time += EMPTY_LAP_POLL
            laps.started = time
        simulator.schedule(RotationStepEvent(time=time, rotation=self, index=index))


class _Laps:
    """今の周が始まった時刻と、時間のかからない周が続いた数。"""

    def __init__(self):
        self.started = None
        self.empty = 0


@dataclass(order=True)
class RotationStepEvent(Event):
    rotation: Rotation = field(compare=False)
    index: int = field(default=0, compare=False)
    # この手で待ち始めた時刻（WaitUntil の timeout 用）
    since: float | None = field(default=None, compare=False)

    def execute(self, simulator):
        state = simulator.state
        rotation = self.rotation
        index = self.index

        # 条件付きの手順（Guard）は同じイベントの中で判定し、真なら包んだ最初の行動へそのまま進む
        while True:
            action = rotation.action(index)
            if not isinstance(action, Guard):
                break
            if action.waits_for_idle and state.busy_until > state.time + EPSILON:
                simulator.schedule(
                    RotationStepEvent(
                        time=state.busy_until,
                        rotation=rotation,
                        index=index,
                    )
                )
                return
            if action.predicate(simulator):
                index += 1
                continue
            # 偽なら包んだ行動を飛ばす。何もしない行動（偽の When）と同じく、次の手は
            # 同時刻の新しいイベントで進める（同時刻のほかのイベントとの順番を揃える）
            rotation.schedule_step(simulator, index + 1 + action.count, state.time)
            return

        # 条件待ち（WaitUntil）: 満たされるまで poll 秒ごとに自分を積み直す
        ready = getattr(action, "ready", None)
        if ready is not None:
            since = state.time if self.since is None or index != self.index else self.since
            if not ready(simulator, state.time - since):
                simulator.schedule(
                    RotationStepEvent(
                        time=state.time + action.poll,
                        rotation=rotation,
                        index=index,
                        since=since,
                    )
                )
                return

        # 発動/詠唱が終わるまで他の操作は禁止。終わる時刻に自分を積み直す
        if action.waits_for_idle and state.busy_until > state.time + EPSILON:
            simulator.schedule(
                RotationStepEvent(
                    time=state.busy_until,
                    rotation=rotation,
                    index=index,
                )
            )
            return

        # 実行中の継続を中止できない手（アクススパイラルの回転中のイマジンなど）は、継続が終わるまで待つ
        if action.blocked_by_channel(simulator):
            simulator.schedule(
                RotationStepEvent(time=state.time + CHANNEL_POLL, rotation=rotation, index=index)
            )
            return

        next_time = action.schedule(simulator, state.time)

        rotation.schedule_step(simulator, index + 1, next_time)
