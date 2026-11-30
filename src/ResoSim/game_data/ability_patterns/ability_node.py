from dataclasses import dataclass

from game_data.abilities.ability import Ability


# アビリティツリーの区分。後半（"second"）は前半で一定ポイント使うまで選べない
FIRST_HALF = "first"
SECOND_HALF = "second"


@dataclass(frozen=True)
class AbilityNode:

    id: str

    display_name: str

    ability: Ability

    children: tuple["AbilityNode", ...] = ()

    # 前半 / 後半。前半しか無い木（Frost Mage）は既定値のままでよい
    section: str = FIRST_HALF
