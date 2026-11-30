from dataclasses import dataclass

from game_data.jobs.skill_slot import SkillSlot
from game_data.jobs.resource_definition import ResourceDefinition
from game_data.seasons.season import Season
from game_data.skills.skill import Skill
from model.modifier import Modifier


@dataclass(frozen=True)
class Job:
    # 型を一意に指す安定したID。表示名（name）と違い、データテーブルのキーに使う
    # （例: game_data/equipment/tables.py の FIXED_SUB_STATS）。
    id: str

    name: str

    skill_slots: tuple[SkillSlot, ...]

    available_skills: tuple[type[Skill], ...]
    available_modules: tuple[type[Modifier], ...]

    resources: tuple[ResourceDefinition, ...]

    # どのシーズンの規則とコンテンツで組むか（game_data/seasons/）。
    # シーズンが違えば別の Job を定義する（型と同じ考え方）。
    season: Season

    main_stat: str | None = None
    main_stat_rate: float = 0

    # ファスト1%あたり何%の速度が上がるか（クラスによって異なりうる）
    fast_to_attack_speed: float = 0.6
    fast_to_chant_speed: float = 1.0

    # ダメージ計算に使う攻撃力/属性の種類（クラスによって異なる）
    damage_type: str = "magic"    # "physical" | "magic"
    element: str = "ice"          # "fire" | "ice"
    # 熟練1%あたりの属性ボーナス上昇率（クラスによって異なる）
    mastery_element_bonus_rate: float = 0.65

    # 耐久力1ポイントあたりの HP（クラスによって異なりうるが現状は全ジョブ 8.5）。
    # HP の式自体は全ジョブ共通で、StatCalculator.build_final にある。
    endurance_to_hp_rate: float = 8.5

    # ジョブ（型）固有の常在機構。アビリティ等と違い選択の余地が無く、その型なら常に働くもの
    # （例: Crimson の「与ダメージの一部が crimson_gauge に変換される」）。
    # gather_modifiers が拾うので、ステータス系フックも on_hit/on_cast も使える。
    # モジュールレベルのシングルトンを共有するので、可変状態を持たせないこと
    # （必要なら BattleState に動的属性で持たせる。factor_patterns/phantom_execution.py 参照）。
    passives: tuple[Modifier, ...] = ()