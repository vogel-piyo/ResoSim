"""S4 の恒常性（共通防御）因子 X1〜X4。

どれも祈願ダメージ軽減で、被ダメージのモデルが無いので**効果は入れていない**（枠を埋めて映痕の回路を
持たせるためにある）。
"""

from game_data.factors.factor_type import FactorType
from game_data.factors.phantom import PhantomFactor, phantom_grades


class _Stasis(PhantomFactor):
    factor_type = FactorType.STASIS


class StasisX1(_Stasis):
    """5m以内の敵への祈願ダメージ軽減+4%（近いほど増え、1mで最大8%）"""
    BASE_NAME = "s4_stasis_x1"


class StasisX2(_Stasis):
    """5m以上離れた敵への祈願ダメージ軽減+4%（遠いほど増え、9mで最大8%）"""
    BASE_NAME = "s4_stasis_x2"


class StasisX3(_Stasis):
    """HP30%未満で30%ダメージ軽減（3秒、リキャスト45秒）"""
    BASE_NAME = "s4_stasis_x3"


class StasisX4(_Stasis):
    """被弾ごとに5秒間 祈願ダメージ軽減+1.2%（10スタック）"""
    BASE_NAME = "s4_stasis_x4"


STASIS_X1 = phantom_grades(StasisX1)
STASIS_X2 = phantom_grades(StasisX2)
STASIS_X3 = phantom_grades(StasisX3)
STASIS_X4 = phantom_grades(StasisX4)
