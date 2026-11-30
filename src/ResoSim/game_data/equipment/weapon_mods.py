"""武器改造の効果（蒼海・暁光の武器のレアステータス①〜④）の `Modifier`。

蒼海（S3）・暁光（S4）の武器はレアステータスを4つ持ち、武器改造で効果を選ぶ
（スタレゾふぁん！「シーズン3の武器･装備入手方法と強化まとめ」「武器･装備入手方法と強化まとめ」）:

- ①② … 共通: 会心+6%／ファスト+6%／幸運+6%／器用さ+6%／万能+8%（**率**に足す）
- ③ …… 型ごと: レイド武器のレアステータスと同じ5種（`tables.JOB_RARE_STAT_CHOICES`）
- ④ …… 型ごと: 増強の3種（物理/魔法増強+4%／条件つきの増強+5〜6%）

③は生ステータスの足し算（`RareStat.field`）で済むが、①②は率、④は条件つきなので、
ここの `Modifier` を `RareStat.modifier` に持たせ、`EquipmentSet.set_modifiers()` が
セット効果と一緒に `Character.equipment_modifiers` へ入れる（`gather_modifiers` が拾う）。

率の行き先は味方のバフと同じ: 会心・幸運・万能は `FinalStat` の率へ、ファスト・器用さは
換算より前の `WorkingStat.fast_bonus`/`mastery_bonus` へ（攻撃速度・属性ボーナスまで届く）。

**仮に決めたこと**:
- 値はレベルで変わらない（表にレベルごとの値が無い）
- ④の「幸運の一撃の増強」は幸運の一撃のダメージにだけ掛かる `FinalStat.lucky_amp`
- 霜天型の「持続ダメージスキル」は発動の継続（`Skill.channel`）のスキル
- 「〜の効果中」はそのスキルが付けるバフ（`Skill.Buff`）が付いている間。スキルを装備していなければ乗らない

モジュールレベルのシングルトンを全 `Character` で共有するので、可変状態を持たせないこと。
"""

from game_data.battle_helpers import count_active, equipped_skill
from model.modifier import Modifier


# ---------------------------------------------------------------------------
# ①② 共通（率）
# ---------------------------------------------------------------------------

class RawRateBonus(Modifier):
    """換算より前に足す率（ファスト・器用さ）。足すだけなので `constant_raw`。"""

    constant_raw = True

    def __init__(self, field, amount):
        self.field = field
        self.amount = amount

    def modify_raw(self, context):
        stat = context.working_stat
        setattr(stat, self.field, getattr(stat, self.field) + self.amount)


class FinalRateBonus(Modifier):
    """変換後の率に足す（会心・幸運・万能）。"""

    def __init__(self, field, amount):
        self.field = field
        self.amount = amount

    def modify_final(self, context):
        stat = context.final_stat
        setattr(stat, self.field, getattr(stat, self.field) + self.amount)


# ---------------------------------------------------------------------------
# ④ 増強
# ---------------------------------------------------------------------------

class AmpBonus(Modifier):
    """物理/魔法増強+X%（`damage_type` のジョブにだけ乗る。`FinalStat.physical_amp`/`magic_amp`）。

    条件はサブクラスの `applies(context)` で書く（既定は常に）。
    """

    def __init__(self, damage_type, amount):
        self.damage_type = damage_type
        self.amount = amount

    def applies(self, context):
        return True

    def modify_final(self, context):
        if context.character.job.damage_type != self.damage_type or not self.applies(context):
            return
        if self.damage_type == "physical":
            context.final_stat.physical_amp += self.amount
        else:
            context.final_stat.magic_amp += self.amount


class SkillTypeAmpBonus(AmpBonus):
    """そのスキル種別の攻撃の増強（「ダメージを与えるマスタリースキルの物理増強+5%」）。"""

    def __init__(self, damage_type, amount, skill_type):
        super().__init__(damage_type, amount)
        self.skill_type = skill_type

    def applies(self, context):
        return context.skill.skill_type == self.skill_type


class ChannelAmpBonus(AmpBonus):
    """持続ダメージスキルの増強（発動の継続のスキルとした。仮）。"""

    def applies(self, context):
        return bool(getattr(context.skill, "channel", False))


class BuffActiveAmpBonus(AmpBonus):
    """そのスキルのバフが付いている間の増強（「イグニッションの効果中物理増強+5%」）。"""

    def __init__(self, damage_type, amount, skill_name):
        super().__init__(damage_type, amount)
        self.skill_name = skill_name

    def applies(self, context):
        battle_state = context.battle_state
        if battle_state is None:
            return False
        skill = equipped_skill(context.character, self.skill_name)
        buff = getattr(type(skill), "Buff", None) if skill is not None else None
        return buff is not None and count_active(battle_state, buff) > 0


class LuckyAmpBonus(Modifier):
    """幸運の一撃の増強（幸運の一撃のダメージにだけ掛かる `FinalStat.lucky_amp`）。

    幸運の一撃のダメージはスキルに依存しないステータスで計算するので、スキルを見ずに足す。
    """

    def __init__(self, damage_type, amount):
        self.damage_type = damage_type
        self.amount = amount

    def modify_final(self, context):
        if context.character.job.damage_type == self.damage_type:
            context.final_stat.lucky_amp += self.amount
