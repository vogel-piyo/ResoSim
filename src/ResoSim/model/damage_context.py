from dataclasses import dataclass

from game_data.skills.skill import Attack, Skill
from engine.battle.battle_state import BattleState
from game_data.character import Character
from model.working_stat import WorkingStat
from model.final_stat import FinalStat


# 「特定のスキルと無関係にステータスだけが欲しい」場面（戦闘開始時の最大HP算出など）で
# skill に入れる中立なプレースホルダ。Modifier のフックはすべて既定の no-op で、
# name/skill_type が None なので「スキル名で分岐する」効果はどれも成立しない。
# None を入れると context.skill.name を見る Modifier が落ちるのでこれを使う。
NO_SKILL = Skill()


@dataclass
class DamageContext:
    """1Hit専用。

    attack=None は「Hitではなくステータスのスナップショットだけが欲しい」場合に使う
    （発動時の攻撃速度/詠唱速度を求める engine/timing.py など）。attack を読むのは
    DamageCalculator だけなので、その用途では None のままで安全に StatCalculator を通せる。
    """
    battle_state: BattleState
    character: Character
    skill: Skill
    attack: Attack | None = None
    working_stat: WorkingStat | None = None
    final_stat: FinalStat | None = None