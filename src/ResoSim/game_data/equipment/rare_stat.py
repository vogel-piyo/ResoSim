"""レアステータス（紫オプション）。

付き方は種別によって3通りある（`EquipmentKind.rare_stat_source`）:

- **選択**（極・匠）… 候補から1つ選ぶ。「装備部位やメインステータスによって、値が異なり
  付けられる種類は限られる」ので `allowed_slots` / `allowed_main_stats` / `allowed_levels` を持つ
- **無し**（虚妄）
- **型ごとの候補から選択**（レイド武器）… ジョブの型ごとに決まった5種のうち1つを選ぶ。
  候補は部位/メインステータスではなく型で決まるので、`RARE_STATS` ではなく
  `tables.JOB_RARE_STAT_CHOICES` が型ごとに持つ（`RAID_RARE_STATS` はその全体の一覧）
- **武器改造で4つ**（蒼海・暁光の武器）… `Equipment.mods` の①〜④。①②は `WEAPON_MOD_COMMON`、
  ③はレイド武器と同じ型ごとの5種、④は `tables.JOB_WEAPON_MOD4_CHOICES`（型ごとの3種）。
  率や条件つきの効果は `field` ではなく `modifier`（`weapon_mods.py`）で効く

値はほとんどが率（%）だが、率でないものもある（HP上限アップは実数 +4000）。行き先の
`field` が率のフィールドか実数のフィールドかで決まるので、`base_value` にはそのまま入れる。
`tables.rare_stat_value` がレベル倍率（現状はどのレベルも 1.0）を掛ける。

部位×メインステータスの対応はスタレゾふぁん！「武器･装備入手方法と強化まとめ」（S3 の版も同じ一覧）の
「【通常装備】レアステータス一覧」どおり。ダメージに効かないもの（ブレイク効率・バリア強度・移動速度・
回復力・全属性耐性）は入れていない。

防具のレアステータスは、S4 の極・匠の筋力の装備でゲーム内で確認した ヘルム: 詠唱速度2%・HP上限、胴・脚・腕輪: HP上限、
ガントレット: 攻撃速度1%・HP上限。HP上限は幅が無くレベルで決まる（220/320 4000・240/340 5000・260/360 6000。`level_values`）。
物理防御力は付かないので入れていない。
"""

from dataclasses import dataclass

from game_data.equipment import weapon_mods as wm
from game_data.equipment.equipment_slot import EquipmentSlot as S


@dataclass(frozen=True)
class RareStat:
    name: str
    display_name: str
    field: str                      # 加算先の CharacterStat フィールド名
    base_value: float               # レベル倍率が 1.0 のときの値
    allowed_slots: tuple = ()       # 付けられる部位（型で固定されるものは空でよい）
    allowed_main_stats: tuple | None = None   # None = メインステータスを問わない
    allowed_levels: tuple | None = None       # None = 装備レベルを問わない
    # 生ステータスの足し算で表せない効果（率・条件つき）。`field` の代わりに `Modifier` で効く
    # （`EquipmentSet.set_modifiers()` が拾う。蒼海・暁光の武器改造）
    modifier: object = None
    # レベルごとの値（{レベル: 値}）。書いたレベルではこちらを使い、ほかのレベルは `base_value`
    level_values: tuple = ()
    def allows(self, slot, main_stat, level):
        if slot not in self.allowed_slots:
            return False
        if self.allowed_main_stats is not None and main_stat not in self.allowed_main_stats:
            return False
        if self.allowed_levels is not None and level not in self.allowed_levels:
            return False
        return True


_PHYSICAL_MAIN_STATS = ("strength", "agility")
_MAGIC_MAIN_STATS = ("intellect",)
_CHANT_MAIN_STATS = ("agility", "intellect")

_ACCESSORY_SLOTS = (S.EARRING, S.NECKLACE, S.RING, S.CHARM)
_ARMOR_SLOTS = (S.HEAD, S.BODY, S.ARMS, S.LEGS, S.BRACELET_LEFT, S.BRACELET_RIGHT)


# --------------------------------------------------------------------------
# 選択して付けるレアステータス（極・匠）
# --------------------------------------------------------------------------

RARE_STATS = (
    # 武器（実測: 攻撃力3.5% / 攻撃速度3.5% / 詠唱速度7% / 対ボスダメージ3.5%）
    RareStat(
        name="weapon_atk_up",
        display_name="物理攻撃力アップ（武器）",
        field="atk_up",
        base_value=0.035,
        allowed_slots=(S.WEAPON,),
        allowed_main_stats=_PHYSICAL_MAIN_STATS,
    ),
    RareStat(
        name="weapon_matk_up",
        display_name="魔法攻撃力アップ（武器）",
        field="atk_magic_up",
        base_value=0.035,
        allowed_slots=(S.WEAPON,),
        allowed_main_stats=_MAGIC_MAIN_STATS,
    ),
    # 攻撃速度はメインステータスを問わず、詠唱速度は敏捷・知力（筋力はその枠がブレイク効率）
    RareStat(
        name="weapon_attack_speed_up",
        display_name="攻撃速度アップ（武器）",
        field="attack_speed_bonus",
        base_value=0.035,
        allowed_slots=(S.WEAPON,),
    ),
    RareStat(
        name="weapon_chant_speed_up",
        display_name="詠唱速度アップ（武器）",
        field="chant_speed_bonus",
        base_value=0.07,
        allowed_slots=(S.WEAPON,),
        allowed_main_stats=_CHANT_MAIN_STATS,
    ),
    RareStat(
        name="weapon_boss_damage_up",
        display_name="対ボスダメージボーナス（武器）",
        field="boss_dmg_bonus",
        base_value=0.035,
        allowed_slots=(S.WEAPON,),
    ),

    # アクセサリー（実測: 攻撃力2% / 攻撃速度2% / 詠唱速度4% / 対ボスダメージ2%）
    RareStat(
        name="atk_up",
        display_name="物理攻撃力アップ",
        field="atk_up",
        base_value=0.02,
        allowed_slots=_ACCESSORY_SLOTS,
        allowed_main_stats=_PHYSICAL_MAIN_STATS,
    ),
    RareStat(
        name="matk_up",
        display_name="魔法攻撃力アップ",
        field="atk_magic_up",
        base_value=0.02,
        allowed_slots=_ACCESSORY_SLOTS,
        allowed_main_stats=_MAGIC_MAIN_STATS,
    ),
    RareStat(
        name="attack_speed_up",
        display_name="攻撃速度アップ",
        field="attack_speed_bonus",
        base_value=0.02,
        allowed_slots=_ACCESSORY_SLOTS,
    ),
    RareStat(
        name="accessory_chant_speed_up",
        display_name="詠唱速度アップ（アクセサリー）",
        field="chant_speed_bonus",
        base_value=0.04,
        allowed_slots=_ACCESSORY_SLOTS,
        allowed_main_stats=_CHANT_MAIN_STATS,
    ),
    RareStat(
        name="boss_damage_up",
        display_name="対ボスダメージボーナス",
        field="boss_dmg_bonus",
        base_value=0.02,
        allowed_slots=_ACCESSORY_SLOTS,
    ),

    # 防具（ダメージに寄与するのはヘルムの詠唱速度2%とガントレットの攻撃速度1%だけ。どちらもメインステータスを問わない。
    # 以前は詠唱速度を防具の全部位・知力だけ、攻撃速度を防具の全部位・筋力と敏捷だけの2%としていた）
    RareStat(
        name="chant_speed_up",
        display_name="詠唱速度アップ",
        field="chant_speed_bonus",
        base_value=0.02,
        allowed_slots=(S.HEAD,),
    ),
    RareStat(
        name="armor_attack_speed_up",
        display_name="攻撃速度アップ（防具）",
        field="attack_speed_bonus",
        base_value=0.01,
        allowed_slots=(S.ARMS,),
    ),
    # 率ではなく実数で加算される。HP の式の「加算値」へ入る（StatCalculator.build_final）。
    # メインステータスを問わず防具全部位に付く。値はレベルで決まる（S3 220 4000・240 5000・260 6000、
    # S4 320 4000・340 5000・360 6000。ゲーム内で確認。幅は無い）
    RareStat(
        name="max_hp_up",
        display_name="HP上限アップ",
        field="hp_bonus",
        base_value=4000,
        allowed_slots=_ARMOR_SLOTS,
        level_values=((220, 4000), (240, 5000), (260, 6000), (320, 4000), (340, 5000), (360, 6000)),
    ),
)


# --------------------------------------------------------------------------
# ジョブの型ごとの候補から1つ選ぶレアステータス（レイド武器）
#
# 付けられるかどうかは部位/メインステータスではなく**ジョブの型**で決まるので、
# `RARE_STATS`（`allows()` で絞る側）には入れず別のタプルに分けてある。どの型が
# どの5種を選べるかは tables.JOB_RARE_STAT_CHOICES が持ち、`Equipment.validate` は
# `allows()` ではなくそちらへの所属で判定する（＝ここでは allowed_slots を空のままにする。
# 空なら `allows()` は常に False なので、極/匠の装備に紛れ込ませることもできない）。
# --------------------------------------------------------------------------

def _raid(name, display_name, field, value):
    return RareStat(name=name, display_name=display_name, field=field, base_value=value)


RAID_INTELLECT_UP = _raid("raid_intellect_up", "知力+6%", "intellect_up", 0.06)
RAID_STRENGTH_UP = _raid("raid_strength_up", "筋力+6%", "strength_up", 0.06)
RAID_MATK_UP = _raid("raid_matk_up", "魔法攻撃力+8%", "atk_magic_up", 0.08)
RAID_ATK_UP = _raid("raid_atk_up", "物理攻撃力+8%", "atk_up", 0.08)
# 物理/魔法ダメージを分ける枠が CharacterStat に無いので、ジョブの damage_type と
# 一致する前提で汎用の dmg_bonus に寄せている。
RAID_DAMAGE_UP = _raid("raid_damage_up", "ダメージ+8%", "dmg_bonus", 0.08)
RAID_ICE_BONUS = _raid("raid_ice_bonus", "氷属性ボーナス+8%", "ice_element_bonus", 0.08)
RAID_FIRE_BONUS = _raid("raid_fire_bonus", "火属性ボーナス+8%", "fire_element_bonus", 0.08)
RAID_CRIT_DAMAGE_UP = _raid("raid_crit_damage_up", "会心ダメージ+15%", "dmg_crit", 0.15)
RAID_CHANT_SPEED_UP = _raid("raid_chant_speed_up", "詠唱速度+10%", "chant_speed_bonus", 0.10)
RAID_LUCK_DAMAGE_UP = _raid("raid_luck_damage_up", "幸運の一撃倍率+20%", "dmg_luck", 0.20)


# レイド武器のレアステータス全体。型ごとの候補（5種）はこの中から選ばれる。
RAID_RARE_STATS = (
    RAID_INTELLECT_UP,
    RAID_STRENGTH_UP,
    RAID_MATK_UP,
    RAID_ATK_UP,
    RAID_DAMAGE_UP,
    RAID_ICE_BONUS,
    RAID_FIRE_BONUS,
    RAID_CRIT_DAMAGE_UP,
    RAID_CHANT_SPEED_UP,
    RAID_LUCK_DAMAGE_UP,
)


# --------------------------------------------------------------------------
# 武器改造（蒼海・暁光の武器のレアステータス①〜④）
#
# ③はレイド武器と同じ（`RAID_RARE_STATS` の型ごとの5種）。①②と④は率・条件つきなので `modifier` で効く。
# `RAID_RARE_STATS` と同じ理由で allowed_slots は空（極/匠の装備に紛れ込まない）。
# --------------------------------------------------------------------------

def _mod(name, display_name, modifier, value):
    return RareStat(name=name, display_name=display_name, field=None, base_value=value, modifier=modifier)


# ①② 共通（会心/ファスト/幸運/器用さ +6%・万能 +8%）
MOD_CRIT = _mod("mod_crit", "会心+6%", wm.FinalRateBonus("crit", 0.06), 0.06)
MOD_FAST = _mod("mod_fast", "ファスト+6%", wm.RawRateBonus("fast_bonus", 0.06), 0.06)
MOD_LUCK = _mod("mod_luck", "幸運+6%", wm.FinalRateBonus("luck", 0.06), 0.06)
MOD_MASTERY = _mod("mod_mastery", "器用さ+6%", wm.RawRateBonus("mastery_bonus", 0.06), 0.06)
MOD_VERSATILITY = _mod("mod_versatility", "万能+8%", wm.FinalRateBonus("versatility", 0.08), 0.08)

WEAPON_MOD_COMMON = (MOD_CRIT, MOD_FAST, MOD_LUCK, MOD_MASTERY, MOD_VERSATILITY)

# ④ 型ごと（増強）
MOD_PHYSICAL_AMP = _mod("mod_physical_amp", "物理増強+4%", wm.AmpBonus("physical", 0.04), 0.04)
MOD_MAGIC_AMP = _mod("mod_magic_amp", "魔法増強+4%", wm.AmpBonus("magic", 0.04), 0.04)
# 炎舞型
MOD_CRIMSON_MASTERY_AMP = _mod(
    "mod_crimson_mastery_amp", "ダメージを与えるマスタリースキルの物理増強+5%",
    wm.SkillTypeAmpBonus("physical", 0.05, "mastery"), 0.05)
MOD_CRIMSON_IGNITION_AMP = _mod(
    "mod_crimson_ignition_amp", "イグニッションの効果中物理増強+5%",
    wm.BuffActiveAmpBonus("physical", 0.05, "ignition"), 0.05)
# 双炎型
MOD_FORMLESS_LUCKY_AMP = _mod(
    "mod_formless_lucky_amp", "幸運の一撃の物理増強+5%", wm.LuckyAmpBonus("physical", 0.05), 0.05)
MOD_FORMLESS_GEAR_AMP = _mod(
    "mod_formless_gear_amp", "バーニングギアの効果中物理増強+5%",
    wm.BuffActiveAmpBonus("physical", 0.05, "burning_gear"), 0.05)
# 氷牙型・霜天型
MOD_PERMA_ICE_AMP = _mod(
    "mod_perma_ice_amp", "パーマフロストの効果中魔法増強+6%",
    wm.BuffActiveAmpBonus("magic", 0.06, "perma_ice"), 0.06)
MOD_ICICLE_LUCKY_AMP = _mod(
    "mod_icicle_lucky_amp", "幸運の一撃の魔法増強+6%", wm.LuckyAmpBonus("magic", 0.06), 0.06)
MOD_FROSTBEAM_DOT_AMP = _mod(
    "mod_frostbeam_dot_amp", "持続ダメージスキルの魔法増強+6%", wm.ChannelAmpBonus("magic", 0.06), 0.06)

WEAPON_MOD_FOURTH = (
    MOD_PHYSICAL_AMP, MOD_MAGIC_AMP,
    MOD_CRIMSON_MASTERY_AMP, MOD_CRIMSON_IGNITION_AMP,
    MOD_FORMLESS_LUCKY_AMP, MOD_FORMLESS_GEAR_AMP,
    MOD_PERMA_ICE_AMP, MOD_ICICLE_LUCKY_AMP, MOD_FROSTBEAM_DOT_AMP,
)

WEAPON_MODS = WEAPON_MOD_COMMON + WEAPON_MOD_FOURTH

_ALL = RARE_STATS + RAID_RARE_STATS + WEAPON_MODS


def rare_stat(spec):
    """名前（str）/ RareStat インスタンスのどちらでも受け取る。"""
    if isinstance(spec, RareStat):
        return spec
    for candidate in _ALL:
        if candidate.name == spec:
            return candidate
    raise ValueError(
        f"Unknown rare stat: {spec!r}. "
        f"available: {sorted(r.name for r in _ALL)}"
    )
