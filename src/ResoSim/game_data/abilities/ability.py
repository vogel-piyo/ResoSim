from model.modifier import Modifier


class Ability(Modifier):
    """アビリティの基底クラス"""

    # ゲーム内の説明に当たる効果の文（GUI のアビリティツリーに出す）。docstring は実装の注記も含むので別に持つ。
    # 数値ノード（`StatNodeAbility`）は「筋力+10」の形を GUI が作るので書かない
    EFFECT = ""
    
