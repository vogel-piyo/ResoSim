"""装備の寄与を表すときに使う「振り分け前」のフィールド名（センチネル）。

装備そのものはジョブを知らない。武器の攻撃力が物理/魔法のどちらに入るか、
メインステータスが筋力/敏捷/知力のどれに入るか、虚妄/レイド武器のステータス1・2が何になるかは
`Job` を見ないと決まらないので、`Equipment` はセンチネル名で寄与を返し、
実フィールドへの解決は `EquipmentSet.contributions(job)` が行う。
"""

# ジョブの main_stat（"strength" / "agility" / "intellect"）へ振り分ける
MAIN_STAT = "main_stat"

# ジョブの damage_type に応じて "atk"（physical）/ "atk_magic"（magic）へ振り分ける
ATTACK = "attack"

# 精錬（`refinement.py`）の精錬攻撃力。ジョブの damage_type で "atk_refinement" / "matk_refinement" へ振り分ける
REFINEMENT_ATTACK = "refinement_attack"

# 虚妄・レイド武器のステータス1・2。型で固定されるので tables.fixed_sub_stats(job.id) で解決する
FIXED_SUB_STAT_1 = "fixed_sub_stat_1"    # 段0（ステータス1）
FIXED_SUB_STAT_2 = "fixed_sub_stat_2"    # 段1（ステータス2）

_FIXED_SUB_STATS = (FIXED_SUB_STAT_1, FIXED_SUB_STAT_2)

SENTINELS = (MAIN_STAT, ATTACK) + _FIXED_SUB_STATS


def fixed_sub_stat(stage):
    """段番号（0/1）に対応する固定サブステータスのセンチネル名。"""
    try:
        return _FIXED_SUB_STATS[stage]
    except IndexError:
        raise ValueError(
            f"固定できるのはステータス1・2 だけ（段 0/1）。given stage: {stage}"
        ) from None
