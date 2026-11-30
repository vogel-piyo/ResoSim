from dataclasses import dataclass, field

from engine.actions import Action, Guard
from engine.events.event import Event


EPSILON = 1e-9


class Rotation(Action):
    """アクションを順に実行する。

    発動時間/詠唱時間は実行時のステータス（バフによる速度上昇など）で変わるため、
    全アクションの時刻を先に確定させることはできない。RotationStepEvent で1手ずつ、
    「キャラクターが操作可能になった時点」で次のアクションを決める。
    """

    def __init__(self, actions):
        self.actions = list(actions)

    def schedule(self, simulator, now):
        if self.actions:
            simulator.schedule(
                RotationStepEvent(time=now, rotation=self, index=0)
            )
        return now


@dataclass(order=True)
class RotationStepEvent(Event):
    rotation: Rotation = field(compare=False)
    index: int = field(default=0, compare=False)
    # この手で待ち始めた時刻（WaitUntil の timeout 用）
    since: float | None = field(default=None, compare=False)

    def execute(self, simulator):
        state = simulator.state
        actions = self.rotation.actions
        index = self.index

        # 条件付きの手順（Guard）は同じイベントの中で判定し、真なら包んだ最初の行動へそのまま進む
        while True:
            if index >= len(actions):
                return
            action = actions[index]
            if not isinstance(action, Guard):
                break
            if action.waits_for_idle and state.busy_until > state.time + EPSILON:
                simulator.schedule(
                    RotationStepEvent(
                        time=state.busy_until,
                        rotation=self.rotation,
                        index=index,
                    )
                )
                return
            if action.predicate(simulator):
                index += 1
                continue
            # 偽なら包んだ行動を飛ばす。何もしない行動（偽の When）と同じく、次の手は
            # 同時刻の新しいイベントで進める（同時刻のほかのイベントとの順番を揃える）
            skipped = index + 1 + action.count
            if skipped < len(actions):
                simulator.schedule(
                    RotationStepEvent(time=state.time, rotation=self.rotation, index=skipped)
                )
            return

        # 条件待ち（WaitUntil）: 満たされるまで poll 秒ごとに自分を積み直す
        ready = getattr(action, "ready", None)
        if ready is not None:
            since = state.time if self.since is None or index != self.index else self.since
            if not ready(simulator, state.time - since):
                simulator.schedule(
                    RotationStepEvent(
                        time=state.time + action.poll,
                        rotation=self.rotation,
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
                    rotation=self.rotation,
                    index=index,
                )
            )
            return

        next_time = action.schedule(simulator, state.time)

        next_index = index + 1
        if next_index < len(actions):
            simulator.schedule(
                RotationStepEvent(
                    time=next_time,
                    rotation=self.rotation,
                    index=next_index,
                )
            )
