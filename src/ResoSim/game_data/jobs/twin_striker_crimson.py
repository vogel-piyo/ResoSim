from game_data.seasons.s4 import SEASON_4
from game_data.job_passives.twin_striker_crimson import TWIN_STRIKER_CRIMSON_PASSIVES
from game_data.jobs.resource_definition import ResourceDefinition
from game_data.jobs.job import Job
from game_data.jobs.twin_striker_common import (
    TWIN_STRIKER_COMMON_SKILLS,
    TWIN_STRIKER_COMMON_MODULES,
    TWIN_STRIKER_COMMON_SKILL_SLOTS,
)

TWIN_STRIKER_RESOURCES = (
    ResourceDefinition(
        # 上限はステータスから算出される（StatCalculator.build_final の HP の式）
        name="hp",
    ),
    ResourceDefinition(
        # 素の上限は100。共通アビリティツリー前半の「上限+50」が乗ると150になる
        # （加算は FinalStat.frame_energy_max_bonus 経由で BattleState が足す）。
        name="frame_energy",
        maximum=100,
        maximum_bonus_stat="frame_energy_max_bonus",
    ),
    ResourceDefinition(
        # 通常攻撃/特殊攻撃の命中で溜めていくので 0 から始まる
        name="frame_soul",
        maximum=5,
        initial=0,
    ),
    ResourceDefinition(
        # 表示上はパーセント。上限は攻撃力×100（戦闘開始時の攻撃力）。
        # 戦闘中に溜めていくゲージなので 0 から始まる。
        name="crimson_gauge",
        initial=0,
        maximum_atk_multiplier=100,
    ),
    ResourceDefinition(
        # アクススパイラルが回転ごとに消費する（実測の最大値1200。満タンで始まる）。
        # 毎秒185、最後の消費から0.30秒後に回復が始まり、読むときに遅延で進める
        # （skills/twin_striker_common.py の regenerate_stamina）
        name="stamina",
        maximum=1200,
    ),
)

TWIN_STRIKER_CRIMSON = Job(
    id="twin_striker_crimson",
    season=SEASON_4,
    name="Twin Striker (Crimson)",
    available_skills=TWIN_STRIKER_COMMON_SKILLS,
    available_modules=TWIN_STRIKER_COMMON_MODULES,
    resources=TWIN_STRIKER_RESOURCES,
    skill_slots=TWIN_STRIKER_COMMON_SKILL_SLOTS,
    # 選択の余地が無い常在機構（アビリティ「炎舞型」＝与ダメージの1%を炎舞ゲージへ変換・熱き戦意、
    # および共通アビリティツリー前半）。どちらもアビリティツリーには載せない。
    passives=TWIN_STRIKER_CRIMSON_PASSIVES,
    main_stat="strength",
    main_stat_rate=0.6,
    damage_type="physical",
    element="fire",
    mastery_element_bonus_rate=0.72,
    endurance_to_hp_rate=8.5,
    fast_to_attack_speed=0.6,
    fast_to_chant_speed=1.0,
)
