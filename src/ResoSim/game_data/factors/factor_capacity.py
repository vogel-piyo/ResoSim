from dataclasses import dataclass

from .factor_type import FactorType


@dataclass(frozen=True)
class FactorCapacity:

    factor_type: FactorType

    amount: int