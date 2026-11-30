from game_data.factors.factor_type import FactorType
from model.modifier import Modifier

class Factor(Modifier):
    """ファクターの基底クラス"""
    factor_type: FactorType
