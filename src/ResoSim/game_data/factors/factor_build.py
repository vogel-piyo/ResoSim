from dataclasses import dataclass
from enum import IntEnum
from game_data.factor_patterns.factor_pattern import FactorPattern


class FactorChoice(IntEnum):
    LEFT = 0
    RIGHT = 1


@dataclass(frozen=True)
class FactorBuild:
    pattern: FactorPattern
    # 分岐ごとの選択（FactorBranch.option の番号。2択なら FactorChoice の LEFT/RIGHT）
    selections: tuple[int, ...]
