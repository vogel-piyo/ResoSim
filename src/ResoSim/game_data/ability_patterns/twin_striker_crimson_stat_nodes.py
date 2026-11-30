"""炎舞アビリティツリーの「数値だけのノード」を作るファクトリ。

ツリーには同じ効果のノードが何度も現れる（耐久力15個・筋力13個・火属性攻撃力6個）ので、
1ノード1クラスにせず StatNodeAbility に値を持たせる。
表示名はゲームどおりどれも同じで、区別は id だけが持つ。
"""

from game_data.abilities.stat_node import StatNodeAbility
from .ability_node import AbilityNode, FIRST_HALF


ENDURANCE = 30
STRENGTH = 10
FIRE_ELEMENT_ATK = 5


def endurance_node(node_id, children=(), section=FIRST_HALF):
    """耐久力+30"""
    return AbilityNode(
        id=node_id,
        display_name="耐久力",
        ability=StatNodeAbility(node_id, "endurance", ENDURANCE),
        children=children,
        section=section,
    )


def strength_node(node_id, children=(), section=FIRST_HALF):
    """筋力+10"""
    return AbilityNode(
        id=node_id,
        display_name="筋力",
        ability=StatNodeAbility(node_id, "strength", STRENGTH),
        children=children,
        section=section,
    )


def fire_atk_node(node_id, children=(), section=FIRST_HALF):
    """火属性攻撃力+5（「炎属性攻撃力」と書かれることもあるが同じもの）"""
    return AbilityNode(
        id=node_id,
        display_name="火属性攻撃力",
        ability=StatNodeAbility(node_id, "atk_fire_element", FIRE_ELEMENT_ATK),
        children=children,
        section=section,
    )
