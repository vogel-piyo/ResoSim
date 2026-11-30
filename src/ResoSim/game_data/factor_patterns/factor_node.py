from dataclasses import dataclass

from game_data.factors.factor_capacity import FactorCapacity
from model.modifier import Modifier


@dataclass(frozen=True)
class FactorNode:

    id: str

    display_name: str

    modifiers: tuple[Modifier, ...] = ()

    capacities: tuple[FactorCapacity, ...] = ()

    # 心相晶のレベルでの解放（S4 の祈願心相晶）。0 ならいつでも有効
    unlock_level: int = 0

    # 効くのにこの分岐（id）の選択が要る（祈願心相晶の最終ノードは分岐E を選んだ先にある）。
    # パターンにその分岐が無ければ（効かないので省いた分岐）要らない
    requires: str | None = None

    # 外せるノードの印（祈願心相晶の固有効果 "core"・精錬 "refinement"。`FactorPattern.active_nodes` の `removed`）。
    # None なら外せない
    removable: str | None = None

    # 親ノード: 外すと、これより後に解放される段（ノード・分岐）へ進めない（祈願心相晶の精錬）
    gates: bool = False
