from dataclasses import dataclass

from game_data.factors.factor_capacity import FactorCapacity
from model.modifier import Modifier
from .factor_node import FactorNode


@dataclass(frozen=True)
class FactorBranch:

    id: str

    display_name: str

    left: FactorNode

    right: FactorNode

    # 3つめ以降の選択肢（S4 の心相儀は2〜4択）。選択は 0=left, 1=right, 2=extra[0] …
    extra: tuple[FactorNode, ...] = ()

    # 心相晶のレベルでの解放（S4 の祈願心相晶）。0 ならいつでも選べる
    unlock_level: int = 0

    @property
    def options(self) -> tuple[FactorNode, ...]:
        return (self.left, self.right, *self.extra)

    def option(self, choice) -> FactorNode:
        options = self.options
        if not 0 <= int(choice) < len(options):
            raise ValueError(
                f"branch {self.id!r} has {len(options)} options; got choice {choice!r}"
            )
        return options[int(choice)]