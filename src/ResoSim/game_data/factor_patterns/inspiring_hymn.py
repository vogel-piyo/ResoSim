"""祈願心相晶「激励聖歌」（大陸版の名前は激励圣咏。支援向け）。

固有効果: 自分と周囲の味方に「激励」（祈願ダメージ+3%）。シミュレーターは自分だけを見るので、自分への分だけ。

分岐の選択肢と効果は下のノードの定義に書いてある。

B（急調連唱／治癒詠唱／戦祷軽吟。回復スキルの後の詠唱速度・回復効果・攻撃速度）・E（護魂絶唱／聖盾旋律。瀕死・被ダメージ軽減）・終（回復スキルの後に激励3.5倍）は
回復スキルを持たないジョブでは効かないので載せていない（終のノードは効果なしで置く）。

**仮**:
- 破甲賛歌の「敵の祈願ダメージ軽減-5%」は自分の祈願ダメージ+5%として扱う
- 最高潮楽章は戦闘開始から30秒ごとの前半15秒（0〜15秒・30〜45秒…）
- 倍率（1.35/1.5倍）は恩恵和音で足した分にも掛かる
"""

from game_data.factor_patterns.oath import branch, has_node_modifier, node, oath_pattern
from game_data.imagines.imagine import add_adaptive_atk_up
from model.modifier import Modifier


PREFIX = "inspiring_hymn"


def _strength(context):
    character = context.character
    scale = 1.0
    if has_node_modifier(character, Amplified):
        scale *= Amplified.MULTIPLIER
    if has_node_modifier(character, Climax):
        if context.battle_state.time % Climax.PERIOD < Climax.DURATION:
            scale *= Climax.MULTIPLIER
    return scale


class Inspiration(Modifier):
    """激励: 祈願ダメージ+3%（と恩恵和音の分）。"""

    DMG_GENMOU = 0.03

    def modify_raw(self, context):
        if not has_node_modifier(context.character, Blessing):
            return
        scale = _strength(context)
        context.working_stat.main_stat_up += Blessing.MAIN_STAT_UP * scale
        add_adaptive_atk_up(context, Blessing.ATK_UP * scale)

    def modify_final(self, context):
        stat = context.final_stat
        stat.dmg_genmou += self.DMG_GENMOU * _strength(context)
        if has_node_modifier(context.character, ArmorBreak):
            stat.dmg_genmou += ArmorBreak.DMG_GENMOU


class Blessing(Modifier):
    """恩恵和音: 激励に筋力/知力/敏捷+1%・攻撃力+3%を追加。"""

    MAIN_STAT_UP = 0.01
    ATK_UP = 0.03


class ArmorBreak(Modifier):
    """破甲賛歌: オーラ内の敵の祈願ダメージ軽減-5%（自分の祈願ダメージ+5%として扱う）。"""

    DMG_GENMOU = 0.05


class Amplified(Modifier):
    """賛歌強化: 激励の効果1.35倍。"""

    MULTIPLIER = 1.35


class Climax(Modifier):
    """最高潮楽章: 30秒ごとに15秒間、激励の効果1.5倍。"""

    PERIOD = 30.0
    DURATION = 15.0
    MULTIPLIER = 1.5


class SoloSublimation(Modifier):
    """独唱昇華: クラスの回復スキルの後10秒間、自分が受ける激励3.5倍（回復スキルが無いので効かない）。"""


INSPIRING_HYMN = oath_pattern(
    id=PREFIX,
    display_name="激励聖歌",
    core=node(f"{PREFIX}_core", "激励", Inspiration()),
    branches=(
        branch(PREFIX, "a",
               node(f"{PREFIX}_blessing", "恩恵和音", Blessing()),
               node(f"{PREFIX}_armor_break", "破甲賛歌", ArmorBreak())),
        branch(PREFIX, "d",
               node(f"{PREFIX}_amplified", "賛歌強化", Amplified()),
               node(f"{PREFIX}_climax", "最高潮楽章", Climax())),
    ),
    capstone=node(f"{PREFIX}_final", "独唱昇華", SoloSublimation()),
)
