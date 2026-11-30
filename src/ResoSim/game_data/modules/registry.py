"""装備可能なパワーコアの一覧。

因子の `FACTOR_REGISTRY` と同じく、名前で引くための一覧。パワーコアはジョブに
紐づかない（「適応物理/魔法攻撃力」のようにジョブ側で行き先が決まる）ので、
`Job.available_modules` にはこのタプルをそのまま載せる。
"""

from game_data.modules.power_cores import (
    AgilityBoost,
    AttackSpeedFocus,
    ChantFocus,
    CritFocus,
    EliteStrike,
    IntellectBoost,
    KiwamiAdaptability,
    KiwamiDamageAmp,
    KiwamiFirstAid,
    KiwamiHpCondense,
    KiwamiHpDrain,
    KiwamiHpWave,
    KiwamiLastStand,
    KiwamiLuckCrit,
    LuckFocus,
    MagicResist,
    MasteryHealBoost,
    PhysicalResist,
    SpecialDamageBoost,
    SpecialHealBoost,
    StrengthBoost,
)


MODULE_REGISTRY = (
    # 基礎ステータス系
    StrengthBoost,
    AgilityBoost,
    IntellectBoost,
    SpecialDamageBoost,
    EliteStrike,
    # 回復系（特殊効果は未実装）
    SpecialHealBoost,
    MasteryHealBoost,
    # 防御系（特殊効果は未実装）
    MagicResist,
    PhysicalResist,
    # 集中系
    ChantFocus,
    AttackSpeedFocus,
    CritFocus,
    LuckFocus,
    # 極系
    KiwamiDamageAmp,
    KiwamiAdaptability,
    KiwamiHpCondense,
    KiwamiFirstAid,
    KiwamiLastStand,
    KiwamiHpWave,
    KiwamiHpDrain,
    KiwamiLuckCrit,
)
