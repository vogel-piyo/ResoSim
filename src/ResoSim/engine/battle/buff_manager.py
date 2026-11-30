from engine.battle.active_modifier import ActiveModifier
from engine.events.event import BuffExpireEvent

class BuffManager:

    # False にすると、Modifier.affects_recast_speed の宣言を無視して、どのバフの増減でも
    # modifier_version を進める（宣言が正しいかを確かめるテスト用）
    trust_recast_neutral = True

    def __init__(self, state, event_queue, debug_log=None):
        self.state = state
        self.events = event_queue
        self.debug_log = debug_log

    def add(self, modifier, duration):
        # バフの増減はリキャスト速度の変化点なので、書き換える前にそこまでの進行を
        # 確定させる（これを怠ると、新しい速度が過去の分にまで遡って適用されてしまう）。
        self.state.recasts.advance(self.state.time)
        expire_time = self.state.time + duration
        active = ActiveModifier(
            modifier=modifier,
            expire_time=expire_time,
        )
        self.state.active_modifiers.append(active)
        self._bump_version(modifier)
        self.events.schedule(
            BuffExpireEvent(
                time=expire_time,
                active_modifier=active,
            )
        )
        if self.debug_log is not None:
            self.debug_log.log_buff_change(self.state.time, "apply", active)

    def _bump_version(self, modifier):
        # リキャスト速度を変えないと宣言したバフ（Modifier.affects_recast_speed）の増減では
        # 進めない。advance() はそれでも呼んでいるので、リキャストの積分の刻みは変わらない
        if modifier.affects_recast_speed or not self.trust_recast_neutral:
            self.state.modifier_version += 1

    def refresh(self, modifier, duration):
        """**重ならないバフ**を付ける。同じ型のバフが有効ならそれを外してから付け直す
        （＝効果時間の更新）。`add` は毎回新しいスタックとして積むので、ゲームで重ならない
        バフ（実像因子X5・時の狭間など）はこちらを使うこと。"""
        for active in [
            a for a in self.state.active_modifiers if type(a.modifier) is type(modifier)
        ]:
            self.remove(active)
        self.add(modifier, duration)

    def remove(self, active_modifier):
        # 付け直し（refresh）で先に外されていれば、失効イベントは何もしない
        if active_modifier not in self.state.active_modifiers:
            return
        self.state.recasts.advance(self.state.time)   # add() と同じ理由
        self.state.active_modifiers.remove(active_modifier)
        self._bump_version(active_modifier.modifier)
        if self.debug_log is not None:
            self.debug_log.log_buff_change(self.state.time, "expire", active_modifier)

    