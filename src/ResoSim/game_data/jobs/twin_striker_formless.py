"""ツインストライカー・双炎型（Twin Striker Formless）。

炎舞と同じく型ごとに独立した `Job`。リソース・共通スキルは炎舞と共有し、違うのは
特殊攻撃（ブレイズアクス → スパイラルブロウ）と Job.passives（炎舞型 → 双炎型）。
"""

from game_data.seasons.s4 import SEASON_4
from game_data.imagines.registry import IMAGINE_REGISTRY
from game_data.job_passives.twin_striker_formless import TWIN_STRIKER_FORMLESS_PASSIVES
from game_data.jobs.job import Job
from game_data.jobs.skill_slot import SkillSlot
from game_data.jobs.twin_striker_common import TWIN_STRIKER_COMMON_MODULES
from game_data.jobs.twin_striker_crimson import TWIN_STRIKER_RESOURCES
from game_data.skills.twin_striker_common import (
    AxeSpiral,
    BlazingSwing,
    BurningGear,
    TwinRush,
    WrathAxe,
)
from game_data.skills.twin_striker_crimson import (
    BurningCross,
    BurningRush,
    Ignition,
    LavaImpact,
    VortexImpact,
)
from game_data.skills.twin_striker_formless import EnergyReflux, SpiralBlow


# 究極スキルは炎舞と同じヴォルテクスインパクト（GameWith の双炎型の基本スキルセット）
_FIXED = (BlazingSwing, SpiralBlow, VortexImpact)
_MASTERY = (
    TwinRush, WrathAxe, AxeSpiral, BurningGear,
    BurningRush, LavaImpact, BurningCross, Ignition,
)

# ロールスキル（いまはエネルギー回流だけ）
_ROLE = (EnergyReflux,)

TWIN_STRIKER_FORMLESS_SKILLS = (*_FIXED, *_MASTERY, *_ROLE, *IMAGINE_REGISTRY)

TWIN_STRIKER_FORMLESS_SKILL_SLOTS = (
    SkillSlot(
        id="fixed",
        display_name="固定スキル",
        capacity=3,
        candidates=_FIXED,
        auto_equip=True,
    ),
    SkillSlot(
        id="mastery",
        display_name="マスタリースキル",
        capacity=4,
        candidates=_MASTERY,
    ),
    SkillSlot(
        id="role",
        display_name="ロールスキル",
        capacity=1,
        candidates=_ROLE,
    ),
    SkillSlot(
        id="imagine",
        display_name="イマジン",
        capacity=2,
        candidates=IMAGINE_REGISTRY,
    ),
)

TWIN_STRIKER_FORMLESS = Job(
    id="twin_striker_formless",
    season=SEASON_4,
    name="Twin Striker (Formless)",
    available_skills=TWIN_STRIKER_FORMLESS_SKILLS,
    available_modules=TWIN_STRIKER_COMMON_MODULES,
    resources=TWIN_STRIKER_RESOURCES,
    skill_slots=TWIN_STRIKER_FORMLESS_SKILL_SLOTS,
    # 選択の余地が無い常在機構（アビリティ「双炎型」と共通アビリティツリー前半）
    passives=TWIN_STRIKER_FORMLESS_PASSIVES,
    # 以下は炎舞と同じ（ジョブの数値は型で変わらないと仮定。器用さ→火属性ボーナスの変換だけは違う）
    main_stat="strength",
    main_stat_rate=0.6,
    damage_type="physical",
    element="fire",
    # 器用さ→火属性ボーナスの変換は炎舞の効果。双炎型には無い（ステータス画面の火属性ボーナス0%。ゲーム内で確認）
    mastery_element_bonus_rate=0.0,
    endurance_to_hp_rate=8.5,
    fast_to_attack_speed=0.6,
    fast_to_chant_speed=1.0,
)
