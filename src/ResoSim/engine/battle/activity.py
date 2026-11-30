from dataclasses import dataclass
from enum import Enum

from game_data.skills.skill import Skill


class ActivityKind(Enum):
    """今キャラクターを占有しているものの種類。"""
    CAST = "cast"        # 発動中
    CHANT = "chant"      # 詠唱中
    CHANNEL = "channel"  # 発動の継続中


@dataclass
class Activity:
    """実行中の発動/詠唱/発動の継続。

    キャンセルの判定はこのインスタンスの同一性で行う（世代カウンタは持たない）。
    スケジュール済みのイベントは自分が生成された時の Activity を握っており、実行時に
    battle_state.activity が同じインスタンスでなければ「既に中止された」とみなして捨てる。
    """
    skill: Skill
    kind: ActivityKind
    start_time: float
    end_time: float | None = None
    # 発動中（CAST）に中止されたか。発動の開始で予約したヒットはこれを見て捨てる（通常攻撃キャンセル）
    cancelled_in_cast: bool = False
    # 発動の継続のティック（ChannelTickEvent）が組んだ (時刻, SkillTiming)。同じティックの
    # Skill.on_channel_tick が、同じ時刻・同じ状態で組み直さずに読む（`tick_timing`）
    tick_timing: tuple | None = None

    def current_tick_timing(self, time):
        """このティックで組んだ SkillTiming（同じ時刻のものだけ。無ければ None）。"""
        tick = self.tick_timing
        if tick is not None and tick[0] == time:
            return tick[1]
        return None


class ActivityManager:

    def __init__(self, state, debug_log=None):
        self.state = state
        self.debug_log = debug_log

    @property
    def current(self):
        return self.state.activity

    def is_current(self, activity):
        return self.state.activity is activity

    def start(self, skill, kind, end_time=None):
        activity = Activity(
            skill=skill,
            kind=kind,
            start_time=self.state.time,
            end_time=end_time,
        )
        self.state.activity = activity
        if self.debug_log is not None:
            self.debug_log.log_activity(self.state.time, "start", activity)
        return activity

    def switch(self, activity, kind, end_time=None):
        """同じ実行の続き（発動 → 発動の継続）へ移行する。"""
        activity.kind = kind
        activity.end_time = end_time
        if self.debug_log is not None:
            self.debug_log.log_activity(self.state.time, "switch", activity)
        return activity

    def finish(self, activity):
        if not self.is_current(activity):
            return
        self.state.activity = None
        if self.debug_log is not None:
            self.debug_log.log_activity(self.state.time, "finish", activity)

    def cancel(self, simulator, reason):
        """実行中のものを中止する（詠唱の中止、発動の継続の中止）。"""
        activity = self.state.activity
        if activity is None:
            return None
        self.state.activity = None
        activity.cancelled_in_cast = activity.kind is ActivityKind.CAST
        # 中止した時点で操作可能になる
        self.state.busy_until = min(self.state.busy_until, self.state.time)
        if self.debug_log is not None:
            self.debug_log.log_activity(self.state.time, "cancel", activity, reason=reason)
        activity.skill.on_cancel(simulator, reason)
        return activity
