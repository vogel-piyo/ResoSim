"""祈願心相晶「夢幻アローレイン」（大陸版の名前は梦幻箭雨。S3「夢幻の矢」の後継）。

固有効果: ダメージ型のマスタリースキルを使うと「夢幻の矢」を召喚する（7秒に1回まで）。召喚するたびに次の本数+1
（最大4本）。特殊攻撃1回ごとにリキャスト-0.6秒。60秒召喚しないと本数が戻る。1本あたり攻撃力500%の自動適応ダメージ。

分岐の選択肢と効果は下のノードの定義に書いてある。

**仮**（S3 の夢幻の矢と同じ）: 最初の召喚は1本。「ダメージ型」は攻撃を持つマスタリースキル。
「会心1%ごとに会心ダメージ+1%」は上限なし（精錬の矢の器用さも同じ。バフの分まで入れた率で見る）。

矢は召喚物の攻撃で、特殊攻撃のスタック（敵が受ける自分のダメージアップ）は乗らない（実測。`Skill.by_summon`）。
"""

from game_data.battle_helpers import state_of
from game_data.factor_patterns.oath import (
    OathStrike, branch, has_node_modifier, node, oath_pattern,
)
from game_data.skills.skill import Attack
from model.modifier import Modifier


PREFIX = "dream_arrow_rain"


def is_damage_mastery(skill):
    mastery = skill.skill_type == "mastery" or skill.used_as_mastery
    return mastery and bool(skill.attacks or skill.channel_attacks)


class DreamArrowS4(OathStrike):
    """夢幻の矢（`count` 本）。"""

    name = "dream_arrow_rain"
    by_summon = True
    RATIO = 5.0
    FIRST_DELAY = 0.18      # 召喚 → 1本目の命中（実測）
    INTERVAL = 0.06         # 続きの矢の間隔（実測）

    def __init__(self, count, can_crit=True):
        self.attacks = tuple(
            Attack(ratio=self.RATIO, fixed=0, delay=self.FIRST_DELAY + self.INTERVAL * index)
            for index in range(count)
        )
        self.can_crit = can_crit

    def modify_settled(self, context):
        stat = context.final_stat
        character = context.character
        if has_node_modifier(character, LuckyArrows):
            # 会心ダメージに足すのは2倍にした後の会心率（実測の矢の会心・非会心16回分がすべて合う）
            stat.crit *= 2
            stat.dmg_crit += stat.crit
        if has_node_modifier(character, MasteryArrows):
            stat.dmg_genmou += stat.mastery
        if has_node_modifier(character, SharpArrows):
            stat.defense_ignore += 1.0


class _RainState:
    def __init__(self):
        self.count = 1
        self.ready_time = 0.0
        self.last_summon = None


class DreamArrowRainCore(Modifier):
    ICD = 7.0
    MAX_COUNT = 4
    RESET = 60.0
    SPECIAL_REDUCTION = 0.6

    def psychoscope_ready_time(self, battle_state):
        """固有効果が次に発動できる時刻（ローテーションの条件 `("psychoscope", ...)` が読む）。"""
        state = getattr(battle_state, "_dream_arrow_rain_state", None)
        return None if state is None else state.ready_time

    def on_cast(self, skill, simulator):
        state = state_of(simulator.state, "_dream_arrow_rain_state", _RainState)
        now = simulator.state.time
        character = simulator.character
        if skill.skill_type == "special":
            reduction = (
                Raid.SPECIAL_REDUCTION if has_node_modifier(character, Raid)
                else self.SPECIAL_REDUCTION
            )
            state.ready_time = max(state.ready_time - reduction, now)
            return
        if not is_damage_mastery(skill) or now + 1e-9 < state.ready_time:
            return
        if state.last_summon is not None and now - state.last_summon > self.RESET:
            state.count = 1
        volley = has_node_modifier(character, Volley)
        count = state.count * (Volley.COUNT_MULTIPLIER if volley else 1)
        simulator.trigger_skill(DreamArrowS4(
            count, can_crit=not has_node_modifier(character, MasteryArrows),
        ))
        for buff_node, buff in ((Lingering, LingeringBuff()), (Gale, GaleBuff()),
                                (Specialist, SpecialistBuff(count))):
            if has_node_modifier(character, buff_node):
                simulator.buff_manager.refresh(buff, buff_node.DURATION)
        maximum = self.MAX_COUNT + (
            ChasingArrows.EXTRA if has_node_modifier(character, ChasingArrows) else 0
        )
        state.count = min(state.count + 1, maximum)
        state.ready_time = now + (Volley.ICD if volley else self.ICD)
        state.last_summon = now


class LuckyArrows(Modifier):
    """会心の矢: 矢の会心率2倍、会心1%ごとに会心ダメージ+1%。"""


class MasteryArrows(Modifier):
    """精錬の矢: 器用さ1%ごとに矢の祈願ダメージ+1%、ただし会心しない。"""


class Raid(Modifier):
    """急襲: 特殊攻撃によるリキャスト短縮が0.9秒に。"""

    SPECIAL_REDUCTION = 0.9


class Volley(Modifier):
    """力溜め連射: リキャスト10秒、召喚本数2倍。"""

    ICD = 10.0
    COUNT_MULTIPLIER = 2


class LingeringBuff(Modifier):
    affects_recast_speed = False

    def modify_active_final(self, context):
        if context.skill.skill_type == "mastery":
            context.final_stat.dmg_genmou += Lingering.DMG_GENMOU


class Lingering(Modifier):
    """余韻: 召喚後6秒、マスタリースキルの祈願ダメージ+20%。"""

    DURATION = 6.0
    DMG_GENMOU = 0.20


class GaleBuff(Modifier):
    affects_recast_speed = False

    def modify_active_final(self, context):
        context.final_stat.dmg_genmou += Gale.DMG_GENMOU


class Gale(Modifier):
    """疾風矢影: 召喚後6秒、祈願ダメージ+10%。

    実測では召喚から8秒続く（矢が残っている2秒の後から6秒を数えているとみられる。特化の矢は召喚から6秒）。
    """

    DURATION = 8.0
    DMG_GENMOU = 0.10


class ChasingArrows(Modifier):
    """追魂の矢: 最大本数+1。"""

    EXTRA = 1


class SharpArrows(Modifier):
    """鋭利の矢: 矢が物理・魔法防御を無視する。"""


class SpecialistBuff(Modifier):
    affects_recast_speed = False

    def __init__(self, count):
        self.count = count

    def modify_active_final(self, context):
        if context.skill.skill_type == "mastery":
            context.final_stat.add_final_dmg(
                Specialist.FINAL_DMG + Specialist.PER_ARROW * self.count
            )


class Specialist(Modifier):
    """特化の矢: 召喚後6秒、マスタリースキルの最終ダメージ+12%＋召喚した本数1本ごとに+0.8%。"""

    DURATION = 6.0
    FINAL_DMG = 0.12
    PER_ARROW = 0.008


DREAM_ARROW_RAIN = oath_pattern(
    id=PREFIX,
    display_name="夢幻アローレイン",
    core=node(f"{PREFIX}_core", "夢幻の矢", DreamArrowRainCore()),
    branches=(
        branch(PREFIX, "a",
               node(f"{PREFIX}_lucky", "会心の矢", LuckyArrows()),
               node(f"{PREFIX}_mastery", "精錬の矢", MasteryArrows())),
        branch(PREFIX, "b",
               node(f"{PREFIX}_raid", "急襲", Raid()),
               node(f"{PREFIX}_volley", "力溜め連射", Volley())),
        branch(PREFIX, "d",
               node(f"{PREFIX}_lingering", "余韻", Lingering()),
               node(f"{PREFIX}_gale", "疾風矢影", Gale())),
        branch(PREFIX, "e",
               node(f"{PREFIX}_chasing", "追魂の矢", ChasingArrows()),
               node(f"{PREFIX}_sharp", "鋭利の矢", SharpArrows())),
    ),
    capstone=node(f"{PREFIX}_final", "特化の矢", Specialist()),
)
