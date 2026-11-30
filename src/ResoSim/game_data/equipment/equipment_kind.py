"""装備の種別（極 / 匠 / 虚妄 / レイド武器）。**構造の規則**だけを持ち、数値は tables.py にある。

同じレベル・同じ部位でも、種別によってサブステータスの段構成が変わる。

| 種別 | ステータス1 | ステータス2 | ステータス3 | レアステータス |
|---|---|---|---|---|
| 極（通常装備）   | 選択（4種）  | 選択（4種）    | 選択（5種）    | 選択 |
| 匠（クラフト）   | 選択（5種）  | **存在しない** | 選択（5種）    | 選択 |
| 虚妄（ルーン）   | **型で固定** | **型で固定**   | 選択（5種）    | **無し** |
| レイド武器       | **型で固定** | **型で固定**   | **存在しない** | 型ごとの5種から選択 |
| 蒼海・暁光（武器）| **型で固定**（仮） | **型で固定**（仮） | **存在しない** | 武器改造で4つ（①②共通・③④型ごと） |

「4種」は部位×メインステータスで1種だけ出現しない規則（`tables.EXCLUDED_SUB_STAT`）を
受ける段のこと。「5種」はその規則を受けず、会心/ファスト/幸運/器用/万能のすべてから
選べる段のこと。**ステータス3は種別を問わず常に自由**で、匠はステータス1も自由。
なお武器にはそもそも「1種出現しない」規則が無い（`EXCLUDED_SUB_STAT` に武器の行が無い）。

段は 0 始まりの番号で扱う（0=ステータス1, 1=ステータス2, 2=ステータス3）。匠は段1が
欠けるだけで、段2は「ステータス3（改鋳ステータス）」のまま（値のテーブルも段2として引く）。

種別によって**着けられる部位とレベルも違う**（虚妄は防具のみ・レイド武器は武器のみ）。
`allowed_slots` / `allowed_levels` がそれで、`Equipment.validate` が検証する。
"""

from dataclasses import dataclass

from game_data.equipment.equipment_slot import EQUIPMENT_SLOTS, EquipmentSlot as S


# 段番号 → 表示名
STAGE_DISPLAY_NAMES = {
    0: "ステータス1",
    1: "ステータス2",
    2: "ステータス3",
}


# レアステータスの付き方（`EquipmentKind.rare_stat_source`）
RARE_CHOICE = "choice"        # 候補から1つ選ぶ（極・匠）
RARE_NONE = "none"            # 付かない（虚妄）
RARE_JOB_CHOICE = "job_choice"  # ジョブの型ごとの候補（5種）から1つ選ぶ（レイド武器）
# 武器改造で4つ選ぶ（蒼海・暁光）。`rare_stat` ではなく `Equipment.mods`（①〜④）に持つ（`weapon_mods.py`）
RARE_WEAPON_MODS = "weapon_mods"


@dataclass(frozen=True)
class EquipmentKind:
    """種別ごとのサブステータスの段構成・レアステータスの付き方・着けられる範囲。

    `restricted_stages` 同士は同じステータスにできない（＝「ステータス1と2は被らない」を
    これで表す）。`fixed_stages` はプレイヤーが選ばずジョブの型だけで決まる段で、
    `Equipment` はジョブを知らないため `fields` のセンチネルとして寄与を返す。
    """

    name: str                       # "kyoku" / "takumi" / "kyomou" / "raid" / "soukai" / "eien"
    display_name: str               # 極 / 匠 / レイド装備 / レイド武器 / 蒼海 / 暁光
    stages: tuple                   # 存在する段
    fixed_stages: tuple             # ジョブの型で固定される段（選択しない）
    restricted_stages: tuple        # 選択するが「1種出現しない」規則を受ける段
    rare_stat_source: str           # RARE_CHOICE / RARE_NONE / RARE_JOB_CHOICE / RARE_WEAPON_MODS
    allowed_slots: tuple            # 着けられる部位
    allowed_levels: tuple           # 存在する装備レベル

    @property
    def chosen_stages(self):
        """プレイヤーが選ぶ段。`Equipment.sub_stats` はこれと同じ順・同じ長さ。"""
        return tuple(s for s in self.stages if s not in self.fixed_stages)

    def allows_slot(self, slot):
        return slot in self.allowed_slots

    def allows_level(self, level):
        return level in self.allowed_levels


# 虚妄（ルーン装備）が着けられるのは ヘルム・胴部・ガントレット・靴・腕輪（左右）だけ
RUNE_SLOTS = (S.HEAD, S.BODY, S.ARMS, S.LEGS, S.BRACELET_LEFT, S.BRACELET_RIGHT)


KYOKU = EquipmentKind(
    name="kyoku",
    display_name="極",
    stages=(0, 1, 2),
    fixed_stages=(),
    restricted_stages=(0, 1),
    rare_stat_source=RARE_CHOICE,
    allowed_slots=EQUIPMENT_SLOTS,
    # 320〜360 は S4（防具は実測、武器は推測。`tables.LEVEL_VALUES`）
    allowed_levels=(220, 240, 260, 320, 340, 360),
)

TAKUMI = EquipmentKind(
    name="takumi",
    display_name="匠",
    stages=(0, 2),          # ステータス2の段が無い
    fixed_stages=(),
    restricted_stages=(),   # ステータス1も自由に選べる
    rare_stat_source=RARE_CHOICE,
    allowed_slots=EQUIPMENT_SLOTS,
    # 320〜360 は S4（推測。`tables.LEVEL_VALUES`）
    allowed_levels=(220, 240, 260, 320, 340, 360),
)

KYOMOU = EquipmentKind(
    name="kyomou",
    # ゲームでは「虚妄」は S3 のレイド装備の一部の名前なので、表示は「レイド装備」（コードの名前は kyomou のまま）
    display_name="レイド装備",
    stages=(0, 1, 2),
    fixed_stages=(0, 1),    # ステータス1・2はジョブの型で決まる
    restricted_stages=(),
    rare_stat_source=RARE_NONE,
    allowed_slots=RUNE_SLOTS,
    # 340〜370 は S4 のレイド防具（`tables.LEVEL_VALUES`）
    allowed_levels=(240, 250, 260, 265, 270, 340, 350, 360, 365, 370),
)

RAID = EquipmentKind(
    name="raid",
    display_name="レイド武器",
    stages=(0, 1),          # 改鋳ステータス（段2）を持たない
    fixed_stages=(0, 1),
    restricted_stages=(),
    rare_stat_source=RARE_JOB_CHOICE,
    allowed_slots=(S.WEAPON,),
    allowed_levels=(250, 270, 350, 370),     # 350・370 は S4（台湾版・大陸版の実測）
)

# 蒼海シリーズの武器（S2 の 100〜180 と、S3 の燼空・蒼海 220〜280）。段構成はレイド武器と同じ（ステータス1・2が等しく、改鋳ステータスが無い）。
# ステータス1・2がジョブの型で決まるかは未確認で、レイド武器と同じとした（仮。`tables.FIXED_SUB_STATS`）。
# レアステータスは武器改造で4つ選ぶ（①②は会心/ファスト/幸運/器用さ/万能、③④は型ごと。`weapon_mods.py`）
SOUKAI = EquipmentKind(
    name="soukai",
    display_name="蒼海",
    stages=(0, 1),
    fixed_stages=(0, 1),
    restricted_stages=(),
    rare_stat_source=RARE_WEAPON_MODS,
    allowed_slots=(S.WEAPON,),
    allowed_levels=(100, 140, 160, 180, 220, 240, 260, 280),   # 100〜180 は S2 の蒼海（`tables.LEVEL_VALUES`）
)

# 暁光シリーズの武器（S4。日本版の名前で、大陸版の告知では「永遠の曜」）。蒼海280 をアップグレードするか新たに作り、380 まで強化する。
# 段構成とレアステータス（武器改造の4つ）は蒼海と同じ
EIEN = EquipmentKind(
    name="eien",
    display_name="暁光",
    stages=(0, 1),
    fixed_stages=(0, 1),
    restricted_stages=(),
    rare_stat_source=RARE_WEAPON_MODS,
    allowed_slots=(S.WEAPON,),
    allowed_levels=(320, 340, 360, 380),
)


# 種別の一覧（最適化が種別を探索するときの列挙口）
EQUIPMENT_KINDS = (KYOKU, TAKUMI, KYOMOU, RAID, SOUKAI, EIEN)


def equipment_kind(spec):
    """名前（str）/ EquipmentKind インスタンスのどちらでも受け取る。"""
    if isinstance(spec, EquipmentKind):
        return spec
    for candidate in EQUIPMENT_KINDS:
        if candidate.name == spec:
            return candidate
    raise ValueError(
        f"Unknown equipment kind: {spec!r}. "
        f"available: {sorted(k.name for k in EQUIPMENT_KINDS)}"
    )


def stage_name(stage):
    return STAGE_DISPLAY_NAMES.get(stage, f"ステータス{stage + 1}")
