from dataclasses import dataclass

from engine.speed_model import SpeedModel

EPSILON = 1e-9


def _charge_time_of(skill_type):
    """チャージ時間。未設定ならリキャスト時間と同じ値を使う。"""
    return getattr(skill_type, "charge_time", 0) or skill_type.recast


def _base_max_charges_of(skill_type):
    return getattr(skill_type, "max_charges", 1)


@dataclass
class _RecastState:
    charges: int
    recast_remaining: float = 0.0          # 残りのリキャスト（基準時間。0以下なら明けている）
    charge_remaining: float | None = None  # 回復中チャージの残り（None なら回復中でない）
    skill: object = None                   # リキャスト速度を引くために渡すスキル
    # 引いたリキャスト速度の写し（RecastManager._rate。同じ版・同じスキルの間は使い回す）
    rate: float = 1.0
    rate_version: int | None = None
    rate_skill: object = None
    # リキャストの始まりを待っている間の、始まる時刻（hold）。None なら待っていない、inf なら時刻が決まっていない
    held_until: float | None = None

    @property
    def idle(self):
        """待っているものが何も無い（＝時間を進めても何も起きない）。"""
        return self.recast_remaining <= 0 and self.charge_remaining is None


class RecastManager:
    """スキルごとのリキャスト時間とチャージを管理する。

    残り時間は**絶対時刻ではなく「残作業量（基準時間）」**で持ち、時間が進むたびに
    その時点のリキャスト速度で消化する。そのためリキャストが走っている最中に
    バフが付けば残りが速く消化され、バフが切れれば等倍に戻る（＝遡って効く）。

    リキャスト時間とチャージ時間は別物で、同時に進む：
    - リキャスト時間 …… 発動/詠唱が始まった瞬間から、再び発動/詠唱できるようになるまで。
      チャージが残っていてもこの時間が明けるまでは使えない。
    - チャージ時間 …… スタック数が減ってから、スタック数が1増加するまで。回復は逐次で、
      回復中のチャージは常に1つだけ。1つ回復し終えた時点から次の回復が始まる
      （charge_time=8 のスキルを t=0 と t=1 に使うと、t=8 と t=16 に1つずつ戻る）。

    リキャスト速度は両方に同率で効く。max_charges=1 のスキルは、実質
    「リキャスト時間だけの単純なクールダウン」として動く。
    """

    def __init__(self):
        self._states: dict[type, _RecastState] = {}
        # スキル型 → 最大チャージ数への加算（アビリティ「クロスラッシュ」など）。
        # 戦闘開始時に Modifier.on_battle_start から登録され、以降は変わらない。
        self._max_charge_bonus: dict[type, int] = {}
        self._time = 0.0
        # skill -> リキャスト速度 を返すコールバック（Simulator が注入する）。
        # 未設定なら等倍（速度0）として動くので、RecastManager 単体でも使える。
        self.rate_provider = None
        # rate_provider の値が変わりうる時点で modifier_version を進めるもの（BattleState）。
        # 設定されていれば、版とスキルが同じ間は rate_provider を呼ばずに前の値を使う
        # （rate_provider＝TimingCalculator.recast_speed 自身が版ごとに同じ値を返すので結果は同じ。
        # 時間が進むたびに待機中の全スキルぶん引くので、呼び出しの手間が大きかった）
        self.rate_version_source = None

    @staticmethod
    def _type_of(skill):
        return skill if isinstance(skill, type) else type(skill)

    def _max_charges(self, skill_type):
        """そのスキルの最大チャージ数（クラスの値＋アビリティ等による加算）。"""
        return _base_max_charges_of(skill_type) + self._max_charge_bonus.get(skill_type, 0)

    def max_charges(self, skill):
        return self._max_charges(self._type_of(skill))

    def set_max_charge_bonus(self, skill, amount):
        """最大チャージ数への加算を設定する（戦闘開始時に1度だけ呼ぶ）。

        add ではなく set なので、同じ発生源から二重に呼ばれても増えない。
        """
        self._max_charge_bonus[self._type_of(skill)] = amount

    def _rate(self, state):
        """単位時間あたりに進むリキャストの量。"""
        if self.rate_provider is None:
            return 1.0
        source = self.rate_version_source
        if source is None:
            return SpeedModel.rate(self.rate_provider(state.skill))
        version = source.modifier_version
        if state.rate_version == version and state.rate_skill is state.skill:
            return state.rate
        rate = SpeedModel.rate(self.rate_provider(state.skill))
        state.rate = rate
        state.rate_version = version
        state.rate_skill = state.skill
        return rate

    def advance(self, now):
        """経過時間の分だけ、待機中のリキャスト/チャージを現在の速度で消化する。

        リキャスト速度は区分的に一定なので、**速度が変わる瞬間（バフの付与/失効）に
        必ず呼ばれていれば**この積分は厳密になる。その責務は BuffManager が持つ。
        """
        dt = now - self._time
        if dt <= 0:
            return
        for skill_type, state in self._states.items():
            if state.idle:
                # 待っているものが無ければ、速度を引く（＝ステータス構築）必要すら無い
                continue
            elapsed = dt
            if state.held_until is not None:
                if now <= state.held_until:
                    continue
                elapsed = now - state.held_until
                state.held_until = None
            progress = elapsed * self._rate(state)
            state.recast_remaining -= progress
            self._recover_charges(skill_type, state, progress)
        self._time = now

    def _recover_charges(self, skill_type, state, progress):
        if state.charge_remaining is None:
            return
        max_charges = self._max_charges(skill_type)
        charge_time = _charge_time_of(skill_type)
        state.charge_remaining -= progress
        while state.charge_remaining <= 0 and state.charges < max_charges:
            state.charges += 1
            # 逐次回復：次のチャージは今回の回復が終わった時点から始まる（余りを繰り越す）
            state.charge_remaining += charge_time
        if state.charges >= max_charges:
            state.charge_remaining = None

    def _state(self, skill, now):
        """時間を now まで進めたうえで、そのスキルの状態を返す。"""
        self.advance(now)
        skill_type = self._type_of(skill)
        state = self._states.get(skill_type)
        if state is None:
            state = _RecastState(charges=self._max_charges(skill_type), skill=skill)
            self._states[skill_type] = state
        elif not isinstance(skill, type):
            # 速度は装備済みインスタンス経由で引きたい（Modifier が isinstance を見るため）
            state.skill = skill
        return state

    def ready(self, skill, now):
        state = self._state(skill, now)
        return state.charges > 0 and state.recast_remaining <= EPSILON

    def remaining(self, skill, now):
        """使用可能になるまでの残り時間（リキャスト待ちとチャージ待ちの遅い方）。

        現在の速度がこのまま続くと仮定した見積もり（将来のバフ変化は読めない）。
        デバッグ表示用で、イベントのスケジュールには使わない。
        """
        state = self._state(skill, now)
        return self._remaining_work(state) / self._rate(state)

    def displayed_remaining(self, skill, now):
        """ゲームのスキルアイコンに出る残りリキャスト（基準時間で数えた残り作業量）。

        ゲームの表示は本来のリキャスト時間に対する割合なので、リキャスト速度が上がって
        いると表示が実時間より速く減る（表示の1.5秒は、速度+30%なら実時間で約1.15秒）。
        プレイヤーが「残りN秒になったら」と判断するのはこちら。
        """
        return self._remaining_work(self._state(skill, now))

    def charges(self, skill, now):
        """今のチャージ数。"""
        return self._state(skill, now).charges

    def displayed_charge_remaining(self, skill, now):
        """回復中のチャージが戻るまでの表示上の残り（基準時間）。チャージが満タンなら0。"""
        remaining = self._state(skill, now).charge_remaining
        return 0.0 if remaining is None else max(0.0, remaining)

    @staticmethod
    def _remaining_work(state):
        work = max(0.0, state.recast_remaining)
        if state.charges <= 0:
            if state.charge_remaining is None:
                return float("inf")
            work = max(work, state.charge_remaining)
        return work

    def start(self, skill, now):
        """1チャージ消費し、リキャストとチャージ回復を同時に開始する。

        チャージ回復は逐次なので、既に回復中のものがあれば新しくは始めない。
        """
        skill_type = self._type_of(skill)
        state = self._state(skill, now)
        state.charges -= 1
        state.recast_remaining = skill_type.recast
        if state.charge_remaining is None:
            state.charge_remaining = _charge_time_of(skill_type)

    def hold(self, skill, now, until=float("inf")):
        """使ったスキルのリキャスト（とチャージ回復）の始まりを until まで遅らせる。

        連続技のように、続きを出し終えてから始まるもの用（`start` の後に呼ぶ）。待っている間は残りが減らず、使えない。
        """
        self._state(skill, now).held_until = until

    def release(self, skill, now):
        """待たせていたリキャストを今から始める。"""
        self._state(skill, now).held_until = None

    def held(self, skill, now):
        """リキャストの始まりを待っているか。"""
        return self._state(skill, now).held_until is not None

    def grant_charge(self, skill, now):
        """リキャストを進めずにチャージだけを1つ返す。

        「特定の条件で発動した瞬間にもう一回同じスキルの使用が可能になり、裏でその次の
        リキャストが平行して進む」タイプの効果はこれで表現する。
        """
        state = self._state(skill, now)
        max_charges = self._max_charges(self._type_of(skill))
        if state.charges < max_charges:
            state.charges += 1
        if state.charges >= max_charges:
            state.charge_remaining = None
        state.recast_remaining = 0.0

    def clear(self, skill):
        self._states.pop(self._type_of(skill), None)

    def reduce(self, skill, seconds, now):
        """リキャスト・チャージの進行をまとめて前倒しする（一回きりの固定秒短縮）。

        「特定の条件でリキャストが N 秒短縮される」効果はこれで表現する。継続的な
        「リキャスト速度+X%」は FinalStat.recast_speed（rate_provider 経由）で表す。

        seconds は基準時間で数える（リキャスト速度による割り増しは受けない）。
        """
        skill_type = self._type_of(skill)
        state = self._states.get(skill_type)
        if state is None:
            return
        self.advance(now)
        if state.held_until is not None:
            return    # まだ始まっていない
        state.recast_remaining -= seconds
        self._recover_charges(skill_type, state, seconds)

    def reset(self, skill):
        skill_type = self._type_of(skill)
        self._states[skill_type] = _RecastState(
            charges=self._max_charges(skill_type),
            skill=skill,
        )

    def reset_all(self):
        self._states.clear()

    def snapshot(self, now):
        self.advance(now)
        return {
            (getattr(skill_type, "name", None) or skill_type.__name__): self._snapshot_entry(skill_type, now)
            for skill_type in self._states
        }

    def remaining_by_type(self, skill_type, now):
        return self._snapshot_entry(skill_type, now)["remaining"]

    def _snapshot_entry(self, skill_type, now):
        state = self._state(skill_type, now)
        return {
            "remaining": self.remaining(skill_type, now),
            "charges": state.charges,
            "max_charges": self._max_charges(skill_type),
        }
