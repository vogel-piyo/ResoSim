"""シーズン4の装備できる因子（幻影因子）の一覧。グレードごとのクラスを展開して並べる。"""

from game_data.factors.common import STASIS_X1, STASIS_X2, STASIS_X3, STASIS_X4
from game_data.factors.twin_striker import TWIN_STRIKER_FACTORS


FACTOR_REGISTRY = (
    *STASIS_X1,
    *STASIS_X2,
    *STASIS_X3,
    *STASIS_X4,
    *TWIN_STRIKER_FACTORS,
)
