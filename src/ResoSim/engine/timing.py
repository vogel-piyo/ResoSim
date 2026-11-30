from dataclasses import dataclass, field

from engine.speed_model import SpeedModel
from game_data.skills.skill import Execution
from model.damage_context import DamageContext


@dataclass(frozen=True)
class SkillTiming:
    """あるスキルを「今」使った場合の実効時間。"""
    use_delay: float          # 使用 → 発動/詠唱の開始
    activation_time: float    # 発動時間 or 詠唱時間（速度適用後）
    hit_delay: float          # 攻撃発生 → 命中
    channel_interval: float   # 発動の継続の攻撃間隔（速度適用後）
    channel_duration: float | None = None   # 発動の継続の長さ（速度適用後）
    channel_first_delay: float = 0.0        # 継続の最初の攻撃だけに足す遅れ（速度適用後）
    # 速度を読むために組んだ FinalStat（組まなかったら None）。同じ時刻・同じ状態で同じスキルの
    # ステータスを読む側が組み直さずに使える（BurningRush の支払い）
    final_stat: object = field(default=None, compare=False, repr=False)

    # リキャスト/チャージ時間はここには入らない。速度が途中で変わっても遡って効くよう、
    # RecastManager が「基準時間 + その時点のリキャスト速度」で一元管理している。

    @property
    def busy_time(self):
        """使用してから、他の操作が可能になるまでの時間（発動時間は後隙まで含む）。"""
        return self.use_delay + self.activation_time


class TimingCalculator:
    """発動時点のステータスから、そのスキルの実効時間を求める。

    速度は fast だけでなくアビリティ/バフからも変わるため、素のステータスではなく
    StatCalculator を通した FinalStat から読む（＝ダメージ計算と同じパイプライン）。
    """

    def __init__(self, stat_calculator):
        self.stat_calculator = stat_calculator
        # リキャスト速度のキャッシュ（BattleState.modifier_version ごと。recast_speed 参照）
        self._recast_speed_version = None
        self._recast_speeds = {}

    def final_stat(self, simulator, skill):
        context = DamageContext(
            battle_state=simulator.state,
            character=simulator.character,
            skill=skill,
            attack=None,
        )
        return self.stat_calculator.build(context)

    def speeds(self, simulator, skill):
        """(攻撃速度, 詠唱速度) を返す。"""
        final = self.final_stat(simulator, skill)
        return final.attack_speed, final.chant_speed

    def by_attack_speed(self, simulator, skill, base):
        """基準時間 `base` をそのスキルの攻撃速度で縮めた実時間（スキルが持つ時間の短縮用）。"""
        attack_speed, _ = self.speeds(simulator, skill)
        return SpeedModel.apply(base, attack_speed)

    def recast_speed(self, simulator, skill):
        """リキャスト速度を返す（RecastManager が毎時刻これを引く）。

        RecastManager は時間が進むたびに待機中の全スキルぶんこれを引くので、毎回
        ステータスを組み直すと実行時間の大半を占める。リキャスト速度はバフの増減でしか
        変わらない（RecastManager の積分もこの前提で厳密になっている）ので、有効なバフの
        並びが同じ間（`BattleState.modifier_version` が同じ間）は同じスキルに同じ値を返す。
        **バフ以外の経路（リソースの量など）でリキャスト速度が変わる効果を足すときは、
        その変化点で `modifier_version` も進めること**（`RecastManager.advance` と同じ責務）。
        """
        version = simulator.state.modifier_version
        if version != self._recast_speed_version:
            self._recast_speed_version = version
            self._recast_speeds = {}
        # スキルは RecastManager が握っているので、キャッシュの間に id が使い回されることはない
        key = id(skill)
        speed = self._recast_speeds.get(key)
        if speed is None:
            speed = self.final_stat(simulator, skill).recast_speed
            self._recast_speeds[key] = speed
        return speed

    @staticmethod
    def _uses_speed(skill):
        """速度で縮む時間を1つでも持つか。

        持たないスキル（発動時間0・継続なしの発動効果など）は、速度がいくつでも
        SpeedModel.apply が0を返すだけなので、ステータスを組まずに済ませる
        （スキルの使用のたびに呼ばれるので、組むと実行時間の2割ほどを占めていた）。
        """
        if skill.execution is Execution.CHANT:
            if skill.chant_time > 0:
                return True
        elif not skill.fixed_cast_time and skill.cast_time > 0:
            return True
        if skill.channel_interval > 0:
            return True
        return skill.channel_duration is not None and skill.channel_duration > 0

    def for_skill(self, simulator, skill):
        final = None
        if self._uses_speed(skill):
            final = self.final_stat(simulator, skill)
            attack_speed, chant_speed = final.attack_speed, final.chant_speed
        else:
            # 使われない（縮める時間がすべて0）。SpeedModel.apply は速度を見ずに0を返す
            attack_speed = chant_speed = 0.0

        if skill.execution is Execution.CHANT:
            activation_time = SpeedModel.apply(skill.chant_time, chant_speed)
        elif skill.fixed_cast_time:
            activation_time = skill.cast_time
        else:
            activation_time = SpeedModel.apply(skill.cast_time, attack_speed)

        # 発動の継続によるダメージの間隔は既定では詠唱速度で短縮される。
        # channel_uses_attack_speed を立てたスキルだけ攻撃速度で短縮する
        # （発動時間0の継続スキルは詠唱速度が意味を持たないため。例: BurningRush）。
        channel_speed = (
            attack_speed if skill.channel_uses_attack_speed else chant_speed
        )

        # 継続の長さも間隔と同じ速度で短縮する。そうしないと速度が上がったときに
        # 「1回の継続で入るダメージの回数」が変わってしまう（バーニングラッシュでは
        # 1回の支払いがちょうど2ヒットぶんを買うことを実測で確かめてある。
        # game_data/skills/twin_striker_crimson.py の BurningRush）。
        duration = skill.channel_duration
        if duration is not None:
            duration = SpeedModel.apply(duration, channel_speed)

        return SkillTiming(
            use_delay=skill.use_delay,
            activation_time=activation_time,
            hit_delay=skill.hit_delay,
            channel_interval=SpeedModel.apply(skill.channel_interval, channel_speed),
            channel_duration=duration,
            channel_first_delay=SpeedModel.apply(skill.channel_first_delay, channel_speed),
            final_stat=final,
        )
