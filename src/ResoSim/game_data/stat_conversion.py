from dataclasses import dataclass


@dataclass(frozen=True)
class StatConversion:
    """装備ステータスを、ダメージ計算で使う 0.0 から 1.0 の割合へ変換する。"""

    crit_denominator: float = 50000
    fast_denominator: float = 50000
    luck_denominator: float = 50000
    mastery_denominator: float = 50000
    versatility_denominator: float = 28000
    element_denominator: float = 11000
    amp_denominator: float = 11000

    # 敏捷1につき増えるファスト（S3 0.8、S4 2.3）
    agility_to_fast: float = 0.8

    # 率に足される基礎値（S3 は会心5%・幸運5%・器用6%）
    crit_base: float = 0.05
    luck_base: float = 0.05
    mastery_base: float = 0.06

    def crit_rate(self, stat, multiplier=1.0):
        stat *= multiplier
        return stat / (stat + self.crit_denominator) + self.crit_base
    
    def fast_rate(self, stat, multiplier=1.0):
        stat *= multiplier
        return stat / (stat + self.fast_denominator)

    def luck_rate(self, stat, multiplier=1.0):
        stat *= multiplier
        return stat / (stat + self.luck_denominator) + self.luck_base
    
    def mastery_rate(self, stat, multiplier=1.0):
        stat *= multiplier
        return stat / (stat + self.mastery_denominator) + self.mastery_base

    def versatility_rate(self, stat, multiplier=1.0):
        stat *= multiplier
        return stat / (stat + self.versatility_denominator)
    
    def element_rate(self, stat, multiplier=1.0):
        stat *= multiplier
        return stat / (stat + self.element_denominator)

    def amp_rate(self, stat, multiplier=1.0):
        """物理/魔法増強強度 → 増強%。"""
        stat *= multiplier
        return stat / (stat + self.amp_denominator)
