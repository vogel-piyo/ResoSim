from ..skills.twin_striker_common import (
    AxeSpiral,
    BlazingSwing,
    BurningGear,
    TwinRush,
    WrathAxe,
)
from ..skills.twin_striker_crimson import (
    BlazeAxe,
    BurningCross,
    BurningRush,
    Ignition,
    LavaImpact,
    VortexImpact,
)
from game_data.imagines.registry import IMAGINE_REGISTRY
from game_data.modules.registry import MODULE_REGISTRY
from .skill_slot import SkillSlot

# 装備できるスキルだけを並べる。アビリティによって派生・追加発動するスキル
# （crimson_impact / final_strike / eruption / flame_spin / flame_area）は
# プレイヤーが選ぶものではないのでここには載せない。
TWIN_STRIKER_COMMON_SKILLS = (
    BlazingSwing,
    BlazeAxe,
    VortexImpact,
    BurningRush,
    LavaImpact,
    BurningCross,
    Ignition,
    # 双炎型で使われる、炎舞でも装備できるマスタースキル
    TwinRush,
    WrathAxe,
    AxeSpiral,
    BurningGear,
    # イマジン（共鳴スキル）はジョブに紐づかないので全種（game_data/imagines/registry.py）
    *IMAGINE_REGISTRY,
)

# パワーコアはジョブに紐づかない（ジョブ側で行き先が決まるだけ）ので全種を候補にする
TWIN_STRIKER_COMMON_MODULES = MODULE_REGISTRY


TWIN_STRIKER_COMMON_SKILL_SLOTS = (
    SkillSlot(
        # 通常攻撃・特殊攻撃・究極スキルは選択の余地が無いので自動で装備される
        id="fixed",
        display_name="固定スキル",
        capacity=3,
        candidates=(BlazingSwing, BlazeAxe, VortexImpact),
        auto_equip=True,
    ),
    SkillSlot(
        id="mastery",
        display_name="マスタリースキル",
        capacity=4,
        candidates=(
            BurningRush, LavaImpact, BurningCross, Ignition,
            TwinRush, WrathAxe, AxeSpiral, BurningGear,
        ),
    ),
    SkillSlot(
        id="imagine",
        display_name="イマジン",
        capacity=2,
        candidates=IMAGINE_REGISTRY,
    ),
)
