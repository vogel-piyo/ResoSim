from dataclasses import dataclass

from game_data.jobs.slot import Slot
from game_data.skills.skill import Skill


@dataclass(frozen=True)
class SkillSlot(Slot[Skill]):
    """どんなスキルを装備できるかを定義する"""
    id: str
    display_name: str
    capacity: int
    candidates: tuple[type[Skill], ...]
    auto_equip: bool = False