from dataclasses import dataclass

@dataclass(frozen=True)
class ResourceDefinition:
    name: str

    # None なら最大値は HP と同じ値になる。hp 自身はもちろん、
    # 「表示上はパーセントだが内部値は HP と同じスケール」なリソース
    # （crimson_gauge）もこちら。数値を書けばその値がそのまま上限になる。
    maximum: float | None = None

    # None なら満タン開始。
    initial: float | None = None

    # 上限へ加算される FinalStat のフィールド名（アビリティ等による「上限+X」）。
    # None なら加算なし。resolved_maximum には含めない——「数値を書いた上限は
    # HP に引きずられない」という resolved_maximum の意味を保つため、
    # 加算は BattleState.from_character 側で行う。
    maximum_bonus_stat: str | None = None

    # 上限を「攻撃力×N」にする（S4 の炎舞ゲージ＝攻撃力×100）。None なら使わない。
    # 攻撃力はジョブの攻撃の種別のもの（戦闘開始時の値。HP と同じく以後の変動には追従しない）
    maximum_atk_multiplier: float | None = None

    def maximum_bonus(self, final_stat):
        """アビリティ等による上限への加算分（指定が無ければ 0）。"""
        if self.maximum_bonus_stat is None:
            return 0
        return getattr(final_stat, self.maximum_bonus_stat)

    def resolved_maximum(self, hp, atk=None):
        """実際の上限を返す（maximum 未指定なら HP と同値。`maximum_atk_multiplier` なら攻撃力×N）。"""
        if self.maximum_atk_multiplier is not None:
            return atk * self.maximum_atk_multiplier
        return hp if self.maximum is None else self.maximum