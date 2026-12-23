"""装備の数値テーブル。**装備に関する数値はすべてここに集める。**

`Equipment` は「どの部位に、どのレベルの、どの種別の、どのステータスを選んだか」という
*選択*だけを持ち、その選択を数値に変換するのがこのモジュール。データが更新されたら、
このファイルの定数（`LEVEL_VALUES` / `EXCLUDED_SUB_STAT` /
`FIXED_SUB_STATS` / `JOB_RARE_STAT_CHOICES`）を差し替えるだけで全体に反映される。

**数値は倍率ではなくレベルごとの絶対値**で持つ。ゲーム側のデータがレベル別の実測値
そのものなので、基準値×倍率に分解すると入力のたびに倍率を逆算する羽目になる。

`allowed_sub_stats` / `allowed_rare_stats` / `allowed_gems` の3つは、ステータス配分の
最適化を行うときの**探索空間の列挙口**でもある（何を選べるかがここで決まる）。
種別とレベルの列挙口は `equipment_kind.EQUIPMENT_KINDS` と `EquipmentKind.allowed_levels`。

出典: https://blueprotocol-fan.com/bpsr-s3-gearing-guide/ （シーズン3）
"""

from dataclasses import dataclass, field

from game_data.equipment.equipment_kind import RARE_JOB_CHOICE, RARE_NONE, RARE_WEAPON_MODS
from game_data.equipment.equipment_slot import EquipmentSlot as S
from game_data.equipment.gem import GEMS
from game_data.equipment.rare_stat import (
    MOD_CRIMSON_IGNITION_AMP,
    MOD_CRIMSON_MASTERY_AMP,
    MOD_CRIT,
    MOD_FAST,
    MOD_FORMLESS_GEAR_AMP,
    MOD_FORMLESS_LUCKY_AMP,
    MOD_FROSTBEAM_DOT_AMP,
    MOD_ICICLE_LUCKY_AMP,
    MOD_LUCK,
    MOD_MAGIC_AMP,
    MOD_MASTERY,
    MOD_PERMA_ICE_AMP,
    MOD_PHYSICAL_AMP,
    RAID_ATK_UP,
    RAID_CHANT_SPEED_UP,
    RAID_CRIT_DAMAGE_UP,
    RAID_DAMAGE_UP,
    RAID_FIRE_BONUS,
    RAID_ICE_BONUS,
    RAID_INTELLECT_UP,
    RAID_LUCK_DAMAGE_UP,
    RAID_MATK_UP,
    RAID_STRENGTH_UP,
    RAID_RARE_STATS as RAID_RARE_STATS_ALL,
    RARE_STATS,
    WEAPON_MOD_COMMON,
)
from game_data.equipment.sub_stat import ALL_SUB_STATS, SubStat


# --------------------------------------------------------------------------
# 種別×レベルの実測値
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class LevelValues:
    """ある種別・あるレベルの装備1点が持つ、選択の余地が無い値。

    武器と防具で数値が違うものは**フィールドを分けてある**。部位ごとの倍率を掛ける形に
    すると「武器だけ進化ステータスが2倍だがメインステータスは同じ」という実データを
    表せないため（掛け算に分解せず、実測値をそのまま置く）。

    進化ステータスも同じ理由で**段ごとの実値**を持つ。以前は「段0の基準値 × 段の比率」で
    導いていたが、虚妄の改鋳ステータス（段2）は本体（段0・1）と**別のレベル刻み**で
    上がる（240/250 が共に 711、260/265/270 が共に 900）ため比率では表せなかった。
    """

    main_stat: float          # メインステータス（部位・種別に依らずレベルだけで決まる）
    endurance: float          # 耐久力（メインステータス×4.5。ダメージ計算では未使用）
    defense: dict             # 防御力（メインステータス名 → 値）。武器以外。未使用
    season_strength: float    # シーズン強度（ダメージ計算では未実装）
    attack: float | None = 0  # 武器攻撃力（武器を持たない種別は 0。None は未入力＝武器を組むとエラー）
    # 進化ステータス（段番号 → 値）。その種別に無い段・無い部位は載せない
    sub_stat: dict = field(default_factory=dict)         # 防具
    weapon_sub_stat: dict = field(default_factory=dict)  # 武器
    # どのシーズンの装備か。シーズン強度（S3 の滅妄強度・S4 の祈り強度）は、着けているジョブのシーズンと
    # 同じシーズンの装備のものだけを数える（`EquipmentSet.contributions`。S4 では S3 の強度はすべて無効。台湾版で確認）
    season: str = "s3"


def _defense(strength):
    """防御力。メインステータスの種類で変わる（筋 : 敏 : 知 = 3.5 : 2 : 1。どのシーズンも同じ）。"""
    return {"strength": strength, "agility": round(strength * 2 / 3.5), "intellect": round(strength / 3.5)}


# レベルだけで決まる部分（どの種別でも共通）を先に持っておく
_MAIN_STAT = {220: 408, 240: 432, 250: 456, 260: 480, 265: 504, 270: 528}
_ENDURANCE = {level: value * 4.5 for level, value in _MAIN_STAT.items()}
_DEFENSE = {
    220: _defense(1190),
    240: _defense(1260),
    250: _defense(1330),
    260: _defense(1400),
    265: _defense(1470),
    270: _defense(1540),
}


def _values(level, season_strength, attack=0, sub_stat=None, weapon_sub_stat=None,
            main_stat=None, endurance=None, defense=None, season="s3"):
    return LevelValues(
        main_stat=_MAIN_STAT[level] if main_stat is None else main_stat,
        endurance=_ENDURANCE[level] if endurance is None else endurance,
        defense=_DEFENSE[level] if defense is None else defense,
        season_strength=season_strength,
        attack=attack,
        sub_stat=dict(sub_stat or {}),
        weapon_sub_stat=dict(weapon_sub_stat or {}),
        season=season,
    )


LEVEL_VALUES = {
    # 極（通常装備・金品質）。武器の進化ステータスは防具のちょうど2倍、
    # 段の配分は 200:100:60
    "kyoku": {
        220: _values(220, season_strength=120, attack=229,
                     sub_stat={0: 1710, 1: 855, 2: 513},
                     weapon_sub_stat={0: 3420, 1: 1710, 2: 1026}),
        240: _values(240, season_strength=201, attack=243,
                     sub_stat={0: 2370, 1: 1185, 2: 711},
                     weapon_sub_stat={0: 4740, 1: 2370, 2: 1422}),
        260: _values(260, season_strength=300, attack=270,
                     sub_stat={0: 3000, 1: 1500, 2: 900},
                     weapon_sub_stat={0: 6000, 1: 3000, 2: 1800}),
        # S4。320 は台湾版の実測（金品質・極・腕・改鋳度100%）、340・360 は大陸版の実測（防具・腕輪）。
        # 強度は祈り強度。防具の進化ステータスは S3 と同じ 200:100:60。耐久力はメインステータス×4.5 に
        # 0〜2のずれがあるので実測値をそのまま置く。
        # 防御力は筋力のもの（320 は実測 1561）。340・360 は実測の無い**仮**で、S4 の実測3件（極320・レイド防具350/370）で
        # ほぼ一定の 防御力÷メインステータス≈2.826 から出した。敏捷・知力は `_defense` の比。
        # 武器: 320 は実測（攻撃力323・進化 12000/6000/3600）。340・360 の進化ステータスは**推測（仮）**で、
        # 極の全レベルで成り立つ「防具の2倍」。攻撃力は「メインステータス×0.585 の四捨五入」（極320 の 552→322.92→323 と
        # 暁光380 の 812→475.02→475 の2件が合う。S3 の武器は ×9/16 で、どちらにも合わない）で、340・360 も
        # 台湾版の匠の武器の実測（342/380。メインステータス・耐久力・祈り強度も同じ）と一致した
        320: _values(320, season_strength=120, attack=323, main_stat=552, endurance=2486,
                     defense=_defense(1561),
                     sub_stat={0: 6000, 1: 3000, 2: 1800},
                     weapon_sub_stat={0: 12000, 1: 6000, 2: 3600}, season="s4"),
        340: _values(340, season_strength=201, attack=342, main_stat=585, endurance=2632,
                     defense=_defense(1652),
                     sub_stat={0: 8000, 1: 4000, 2: 2400},
                     weapon_sub_stat={0: 16000, 1: 8000, 2: 4800}, season="s4"),
        360: _values(360, season_strength=300, attack=380, main_stat=650, endurance=2925,
                     defense=_defense(1837),
                     sub_stat={0: 13500, 1: 6750, 2: 4050},
                     weapon_sub_stat={0: 27000, 1: 13500, 2: 8100}, season="s4"),
    },
    # 匠（クラフト装備）。段0は極の 1.35 倍だが、段が1つ少ない（ステータス2が無い）ので
    # 合計では極を下回る——「1つあたりの数値は大きいが合計は少ない」。段の配分は 200:—:40。
    # メインステータス・シーズン強度・武器攻撃力は極と同じ。
    "takumi": {
        220: _values(220, season_strength=120, attack=229,
                     sub_stat={0: 2295, 2: 459},
                     weapon_sub_stat={0: 4590, 2: 918}),
        240: _values(240, season_strength=201, attack=243,
                     sub_stat={0: 3195, 2: 639},
                     weapon_sub_stat={0: 6390, 2: 1278}),
        260: _values(260, season_strength=300, attack=270,
                     sub_stat={0: 4050, 2: 810},
                     weapon_sub_stat={0: 8100, 2: 1620}),
        # S4 の武器は台湾版の実測（匠の武器 320/340/360 の完成度100。ステータス1 16125/21750/36375）。
        # メインステータス・耐久力・祈り強度・武器攻撃力は極と同じ（極の値と一致した）。
        # 段2（ステータス3）は S3 の匠と同じく段0の0.2倍、防具は武器の半分の**切り捨て**（どちらもスタレゾふぁん！
        # 「武器･装備入手方法と強化まとめ」の装備ステータスの表どおり。以前は防具を切り上げにしていた）。防御力は極と同じ
        320: _values(320, season_strength=120, attack=323, main_stat=552, endurance=2486,
                     defense=_defense(1561),
                     sub_stat={0: 8062, 2: 1612},
                     weapon_sub_stat={0: 16125, 2: 3225}, season="s4"),
        340: _values(340, season_strength=201, attack=342, main_stat=585, endurance=2632,
                     defense=_defense(1652),
                     sub_stat={0: 10875, 2: 2175},
                     weapon_sub_stat={0: 21750, 2: 4350}, season="s4"),
        360: _values(360, season_strength=300, attack=380, main_stat=650, endurance=2925,
                     defense=_defense(1837),
                     sub_stat={0: 18187, 2: 3637},
                     weapon_sub_stat={0: 36375, 2: 7275}, season="s4"),
    },
    # 虚妄（ルーン装備）。防具のみなので武器の値は持たない。
    # 段0と段1は等しく、**改鋳ステータス（段2）は本体と別のレベル刻み**で上がる
    # （240/250 が共に 711、260/265/270 が共に 900）。比率では表せないので実値で持つ。
    "kyomou": {
        240: _values(240, season_strength=201, sub_stat={0: 2370, 1: 2370, 2: 711}),
        250: _values(250, season_strength=201, sub_stat={0: 2700, 1: 2700, 2: 711}),
        260: _values(260, season_strength=300, sub_stat={0: 3000, 1: 3000, 2: 900}),
        265: _values(265, season_strength=300, sub_stat={0: 3150, 1: 3150, 2: 900}),
        270: _values(270, season_strength=300, sub_stat={0: 3300, 1: 3300, 2: 900}),
        # S4 のレイド防具（大陸版の実測）。段構成が虚妄と同じ（ステータス1・2が等しく、改鋳ステータスは別の刻み）
        # なので、この種別の S4 のレベルとして持つ（S3 のシリーズ＝幻夢・虚蝕は付かない。`allowed_series`）。
        # 改鋳ステータスは同じ祈り強度の極と同じ（350 は極340 の 2400、370 は極360 の 4050）。
        # ステータス1・2 は 350 が極340 と極360 のちょうど中間、370 が極360 から 350→360 の伸びの半分
        # （S3 の 250→260→265→270 と同じ刻み方）。ステータス1・2 がジョブの型で決まるかは未確認（S3 の虚妄に合わせた）。
        # 防御力は 350 が知力の装備の 498（筋力に直して×3.5）、370 が筋力の装備の 2019。
        # 340 は台湾版の実測（強度201・防御力1652・筋力585・耐久力2632・ステータス1・2 8000）で、極340 と同じ値だった
        # （上の「ステータス1・2 は極と同じ」の読みどおり）。改鋳ステータスは極340 と同じ 2400（仮）。
        # 360・365 はスタレゾふぁん！「武器･装備入手方法と強化まとめ」の表（以前は推測で、360 は合っていた。
        # 365 のステータス1・2 は 360 と 370 の中間の 14188 としていたが、表では 14250）
        340: _values(340, season_strength=201, main_stat=585, endurance=2632,
                     defense=_defense(1652),
                     sub_stat={0: 8000, 1: 8000, 2: 2400}, season="s4"),
        350: _values(350, season_strength=201, main_stat=617, endurance=2778,
                     defense=_defense(1743),
                     sub_stat={0: 10750, 1: 10750, 2: 2400}, season="s4"),
        360: _values(360, season_strength=300, main_stat=650, endurance=2925,
                     defense=_defense(1837),
                     sub_stat={0: 13500, 1: 13500, 2: 4050}, season="s4"),
        365: _values(365, season_strength=300, main_stat=682, endurance=3071,
                     defense=_defense(1928),
                     sub_stat={0: 14250, 1: 14250, 2: 4050}, season="s4"),
        370: _values(370, season_strength=300, main_stat=715, endurance=3217,
                     defense=_defense(2019),
                     sub_stat={0: 14875, 1: 14875, 2: 4050}, season="s4"),
    },
    # レイド武器。武器のみなので防具の値は持たない。シーズン強度が他より高い。
    # 改鋳ステータス（段2）を持たず、段0と段1は等しい。
    # Lv270 のメインステータスは他の種別の Lv270（528）ではなく 547（ゲームの装備画面で確認）。
    # 耐久力も 547×4.5 の 2462（スタレゾふぁん！の S3 の装備ステータスの表。以前は 528×4.5 の 2376 だった。HP には使わない）
    "raid": {
        250: _values(250, season_strength=252, attack=256,
                     weapon_sub_stat={0: 5400, 1: 5400}),
        270: _values(270, season_strength=375, attack=307, main_stat=547, endurance=2462,
                     weapon_sub_stat={0: 7800, 1: 7800}),
        # S4（大陸版の実測: 強度375・物理攻撃433・敏捷741・耐久力3334）。進化ステータスは 35000/35000
        # （スタレゾふぁん！「武器･装備入手方法と強化まとめ」の表。以前は 17500/17500 としていたが、それは暁光380 の値で、
        # 350 の 21500 より低くなっていた。S3 でもレイド武器270 の 7800 は蒼海280 の 3900 のちょうど2倍で、表の 35000 も
        # 暁光380 の 17500 のちょうど2倍）。
        # 攻撃力は 741×0.585=433.5→433（S4 の武器の式）、耐久力はメインステータス×4.5。
        # レアステータスは S3 と同じ型ごとの5種とした（仮。maxroll の S4 のガイドの推奨も S3 の候補の中）
        # 350 は台湾版の実測（強度252・物理攻撃力361・筋力617・耐久力2778・進化ステータス 21500/21500）。
        # 攻撃力は 617×0.585=360.9→361 で S4 の武器の式どおり
        350: _values(350, season_strength=252, attack=361, main_stat=617, endurance=2778, defense={},
                     weapon_sub_stat={0: 21500, 1: 21500}, season="s4"),
        370: _values(370, season_strength=375, attack=433, main_stat=741, endurance=3334, defense={},
                     weapon_sub_stat={0: 35000, 1: 35000}, season="s4"),
    },
    # 燼空・蒼海シリーズの武器（S3。S2 の Lv180 蒼海武器をアップグレードして 220、強化して 280 まで）。
    # スタレゾふぁん！「シーズン3の武器･装備入手方法と強化まとめ」の装備ステータスの表（完成度100）。
    # ステータス1・2が等しく改鋳ステータスを持たない。240/260 の強度・攻撃力・メインステータス・耐久力は
    # レイド武器250/270 と同じ。攻撃力は S3 の武器の式（メインステータス×9/16 の切り捨て）どおり。
    # レアステータスは武器改造で選ぶ4つ（`weapon_mods.py`）
    "soukai": {
        # S2 の蒼海（Lv100 でクラフトし 140/160/180 へ強化。Lv120 は無い）。ゲームウィズ「海武器(蒼海シリーズ)の作り方と性能」の
        # 各装備Lvのステータスの表（https://gamewith.jp/bpsr/562851 ）。強度は S2 の幻夢強度（S2 の装備なので S3・S4 のジョブでは数えない）。
        # 表の「推奨ステータス」は 100 が「6%」だけ、140/160/180 が「6%」と +702/+983/+1240。+の値は推奨ステータス
        # （ステータス1・2。炎舞なら会心・ファスト）それぞれの固定値（ゲーム内で確認。100 は0）。「6%」は武器改造①の
        # 推奨ステータス+6% に当たると見ている。S2 の蒼海はクラスごとに決まった2つの効果（会心ダメージ+15%・増強など）を持ち、
        # 選ぶ形ではなかったが、ツインストライカーの行が無いので、武器改造の4枠は S3 の蒼海と同じとした（仮）。
        # 攻撃力は S3 の式（メインステータス×9/16 の切り捨て）に合わない（100 は 231→128、140 は 268→151）。160/180 の
        # 攻撃力・メインステータス・耐久力は S2 のレイド武器170 と蒼海220 と同じ
        100: _values(100, season_strength=80, attack=128, main_stat=231, endurance=925, defense={},
                     weapon_sub_stat={0: 0, 1: 0}, season="s2"),
        140: _values(140, season_strength=134, attack=151, main_stat=268, endurance=1209, defense={},
                     weapon_sub_stat={0: 702, 1: 702}, season="s2"),
        160: _values(160, season_strength=250, attack=205, main_stat=364, endurance=1641, defense={},
                     weapon_sub_stat={0: 983, 1: 983}, season="s2"),
        180: _values(180, season_strength=300, attack=225, main_stat=400, endurance=1800, defense={},
                     weapon_sub_stat={0: 1240, 1: 1240}, season="s2"),
        220: _values(220, season_strength=180, attack=225, main_stat=400, endurance=1800, defense={},
                     weapon_sub_stat={0: 1710, 1: 1710}),
        240: _values(240, season_strength=252, attack=256, main_stat=456, endurance=2052, defense={},
                     weapon_sub_stat={0: 2370, 1: 2370}),
        260: _values(260, season_strength=375, attack=307, main_stat=547, endurance=2462, defense={},
                     weapon_sub_stat={0: 2700, 1: 2700}),
        280: _values(280, season_strength=525, attack=337, main_stat=600, endurance=2700, defense={},
                     weapon_sub_stat={0: 3900, 1: 3900}),
    },
    # 暁光シリーズの武器（S4。大陸版の名前は永遠の曜。蒼海280 を320へ鍛造したもの、または直接鍛造し、380 まで強化）。
    # スタレゾふぁん！「武器･装備入手方法と強化まとめ」の装備ステータスの表（380 は大陸版の実測とも一致）。
    # ステータス1・2が等しく改鋳ステータスを持たない（蒼海と同じ形）。340/360 の強度・攻撃力・メインステータス・
    # 耐久力はレイド武器350/370 と同じ。320 の攻撃力・メインステータス・耐久力は蒼海280 と同じで、攻撃力は S4 の武器の式
    # （×0.585 の四捨五入＝351）ではなく S3 の式（×9/16 の切り捨て＝337）に合う。レアステータスは蒼海と同じ4つ
    "eien": {
        320: _values(320, season_strength=180, attack=337, main_stat=600, endurance=2700, defense={},
                     weapon_sub_stat={0: 6000, 1: 6000}, season="s4"),
        340: _values(340, season_strength=252, attack=361, main_stat=617, endurance=2778, defense={},
                     weapon_sub_stat={0: 8000, 1: 8000}, season="s4"),
        360: _values(360, season_strength=375, attack=433, main_stat=741, endurance=3334, defense={},
                     weapon_sub_stat={0: 10750, 1: 10750}, season="s4"),
        380: _values(380, season_strength=525, attack=475, main_stat=812, endurance=3656, defense={},
                     weapon_sub_stat={0: 17500, 1: 17500}, season="s4"),
    },
}

# --------------------------------------------------------------------------
# 完成度（S4）
# --------------------------------------------------------------------------
#
# S4 の極・匠（と紫品質の極）・レイド防具は**完成度**（1〜100 の整数）を持ち、`LEVEL_VALUES` は完成度100の値。
# ゲームが示す**最小値**（完成度1より少し低い。完成度0の値とみなす）を `LOW_LEVEL_VALUES` に持ち、その間を
# **直線で補って切り捨てる**（`completeness_value`。値＝最小値＋(最大値−最小値)×完成度÷100）。
# 台湾版の極320の防具（完成度 1/2/3/61/71）の31点のうち30点がこの式どおりで、残り1点も ±1（ステータス1の61）。
# レイド武器・蒼海・暁光の完成度は常に100。
#
# 実測（台湾版）: 最小値は 匠の武器 320/340/360（強度45/93/168・攻撃力296/315/326・筋力507/539/559・
# 耐久力2281/2427/2515・ステータス1 12000/14250/16875）とレイド防具340（強度93・防御力1522・筋力539・
# 耐久力2427・ステータス1・2 5250）。極320の防具は完成度1〜71の値から最小値を逆算した（防御力1431・
# ステータス1/2/3 4500/2250/1350＝最大値の0.75倍）。レイド防具350 は完成度37の値（強度132・防御力1628・筋力576・
# 耐久力2594・ステータス1・2 7600・ステータス3 1880）から逆算した（`_RAID_ARMOR_LOW`）。
# **推測（仮）**:
# - 最小値は、最大値に対する比が同じ祈り強度の段（320＝祈り強度120／340・350＝201／360〜370＝300）の実測と同じ。
#   強度・攻撃力・メインステータス・耐久力・防御力は種別と部位に依らず同じ比（極と匠・レイド防具の最大値・最小値が
#   同じだった）
# - 進化ステータスの比は、極320 が防具の実測（0.75）、極340 とレイド防具340 がレイド防具340 の実測（0.65625）、
#   匠は匠の武器の実測（0.744/0.655/0.464）、極360 は 6250÷13500。段・部位では変わらない
# - レイド防具 360・365・370 は比ではなく `_RAID_ARMOR_LOW` の値（根拠はそこ）
# 紫品質は極と同じ値で、完成度が80まで・レアステータスが付かない（`Equipment.quality`）。

MAX_COMPLETENESS = 100
PURPLE_MAX_COMPLETENESS = 80

# 祈り強度の段ごとの、実測した最大値と最小値（強度, 攻撃力, メインステータス, 耐久力, 防御力（筋力））
_TIER_MEASURED = {
    320: ((120, 323, 552, 2486, 1561), (45, 296, 507, 2281, 1431)),
    340: ((201, 342, 585, 2632, 1652), (93, 315, 539, 2427, 1522)),
    360: ((300, 380, 650, 2925, 1837), (168, 326, 559, 2515, 1578)),
}
# 種別 → レベル → (祈り強度の段, 進化ステータスの最小値÷最大値)
_COMPLETENESS_LEVELS = {
    "kyoku": {320: (320, 0.75), 340: (340, 5250 / 8000), 360: (360, 6250 / 13500)},
    "takumi": {320: (320, 12000 / 16125), 340: (340, 14250 / 21750), 360: (360, 16875 / 36375)},
    "kyomou": {340: (340, 5250 / 8000)},
}
# レイド防具 350〜370 の最小値（強度, 防御力（筋力）, メインステータス, 耐久力, ステータス1・2, ステータス3）。
# 350 は完成度37の実測からの逆算、360・365・370 はゲームデータの値（350 も逆算と一致）。
# 最大値に対する比は 340 と違うので、比では求めない。
_RAID_ARMOR_LOW = {
    350: (93, 1561, 552, 2486, 5750, 1575),
    360: (168, 1578, 559, 2515, 6250, 1875),
    365: (168, 1669, 591, 2661, 6625, 1875),
    370: (168, 1743, 617, 2778, 6875, 1875),
}


def _low(high, tier, sub_ratio):
    """最小値（完成度0）。完成度100の値に、祈り強度の段の実測の比を掛けて四捨五入する。"""
    (s_hi, a_hi, m_hi, e_hi, d_hi), (s_lo, a_lo, m_lo, e_lo, d_lo) = _TIER_MEASURED[tier]

    def scaled(table):
        return {stage: _round_half_up(value * sub_ratio) for stage, value in table.items()}

    return LevelValues(
        main_stat=_round_half_up(high.main_stat * m_lo / m_hi),
        endurance=_round_half_up(high.endurance * e_lo / e_hi),
        defense={name: _round_half_up(value * d_lo / d_hi) for name, value in high.defense.items()},
        season_strength=_round_half_up(high.season_strength * s_lo / s_hi),
        attack=_round_half_up(high.attack * a_lo / a_hi),
        sub_stat=scaled(high.sub_stat),
        weapon_sub_stat=scaled(high.weapon_sub_stat),
        season=high.season,
    )


def _round_half_up(value):
    return int(value + 0.5) if value >= 0 else -int(-value + 0.5)


LOW_LEVEL_VALUES = {
    kind: {level: _low(LEVEL_VALUES[kind][level], tier, ratio) for level, (tier, ratio) in levels.items()}
    for kind, levels in _COMPLETENESS_LEVELS.items()
}
LOW_LEVEL_VALUES["kyomou"].update({
    level: _values(level, season_strength=strength, main_stat=main_stat, endurance=endurance,
                   defense=_defense(defense), sub_stat={0: sub, 1: sub, 2: recast}, season="s4")
    for level, (strength, defense, main_stat, endurance, sub, recast) in _RAID_ARMOR_LOW.items()
})


def has_completeness(kind, level):
    """その種別・レベルの装備が完成度を持つ（100未満にできる）か。"""
    return level in LOW_LEVEL_VALUES.get(kind.name, {})


def completeness_value(low, high, completeness):
    """最小値 `low`（完成度0）と完成度100の値 `high` の間を直線で補って切り捨てる。"""
    if completeness == MAX_COMPLETENESS:
        return high
    return int(low + (high - low) * completeness / MAX_COMPLETENESS + 1e-9)


def _low_values(kind, level, completeness):
    if completeness == MAX_COMPLETENESS:
        return None
    if not 1 <= completeness <= MAX_COMPLETENESS:
        raise ValueError(f"完成度は 1〜{MAX_COMPLETENESS}: {completeness}")
    if not has_completeness(kind, level):
        raise ValueError(f"{kind.display_name}{level} は完成度を持たない（完成度は100だけ）")
    return LOW_LEVEL_VALUES[kind.name][level]


# 全種別を通して存在する装備レベル（種別ごとの一覧は EquipmentKind.allowed_levels）
LEVELS = tuple(sorted(_MAIN_STAT))

# レアステータスのレベル倍率。実測では率がレベルで変わる証拠が無いので現状すべて 1.0
RARE_STAT_LEVEL_SCALE = {level: 1.0 for level in LEVELS}


def level_values(kind, level):
    """種別×レベルの実測値を返す（その種別に無いレベルはここで弾く）。"""
    by_level = LEVEL_VALUES.get(kind.name)
    if by_level is None:
        raise ValueError(
            f"LEVEL_VALUES に種別 {kind.name!r} の数値が無い。"
            f" available: {sorted(LEVEL_VALUES)}"
        )
    try:
        return by_level[level]
    except KeyError:
        raise ValueError(
            f"{kind.display_name} に装備レベル {level!r} は無い。"
            f" available: {sorted(by_level)}"
        ) from None


@dataclass(frozen=True)
class SlotBase:
    """種別×部位×レベルで決まる、選択の余地が無い基礎値。"""

    season_strength: float      # 未実装（保持のみ）
    attack: float               # 武器のみ。物理/魔法の振り分けは Job が決める
    defense: float              # 武器以外。未実装（保持のみ）
    main_stat: float            # 筋力/敏捷/知力の振り分けは Job が決める
    endurance: float            # 未実装（保持のみ）


def has_values(kind, slot, level):
    """その種別×部位×レベルの数値が入っているか（まだ入っていないものがある）。"""
    values = LEVEL_VALUES.get(kind.name, {}).get(level)
    if values is None:
        return False
    if slot is S.WEAPON:
        return values.attack is not None and bool(values.weapon_sub_stat)
    return bool(values.sub_stat)


def base_values(kind, slot, level, main_stat, completeness=MAX_COMPLETENESS):
    """種別×部位×レベル（×完成度）の基礎値を返す。

    防御力はメインステータスの種類で変わるため `main_stat`（"intellect" 等）を受け取る。
    """
    values = level_values(kind, level)
    is_weapon = slot is S.WEAPON
    if is_weapon and values.attack is None:
        raise ValueError(f"{kind.display_name}{level} の武器の値はまだ入っていない")
    low = _low_values(kind, level, completeness)

    def at(field_low, field_high):
        return field_high if low is None else completeness_value(field_low, field_high, completeness)

    return SlotBase(
        season_strength=at(low and low.season_strength, values.season_strength),
        attack=at(low and low.attack, values.attack) if is_weapon else 0,
        defense=0 if is_weapon else at(
            low and low.defense.get(main_stat, 0), values.defense.get(main_stat, 0)),
        main_stat=at(low and low.main_stat, values.main_stat),
        endurance=at(low and low.endurance, values.endurance),
    )


def sub_stat_value(kind, slot, level, stage, completeness=MAX_COMPLETENESS):
    """進化ステータス（段 0~2）の値（完成度を渡せばその完成度の値）。

    武器は防具と数値が違う（極ではちょうど2倍）ので、専用のフィールドから引く。
    その種別に無い段（匠のステータス2・レイド武器の改鋳）や、その種別が着けられない側の
    部位（虚妄の武器・レイド武器の防具）は、黙って 0 を返さずエラーにする。
    """
    values = level_values(kind, level)
    table = values.weapon_sub_stat if slot is S.WEAPON else values.sub_stat
    try:
        high = table[stage]
    except KeyError:
        raise ValueError(
            f"{kind.display_name} の {slot.display_name} には段 {stage} の値が無い。"
            f" available stages: {sorted(table)}"
        ) from None
    low = _low_values(kind, level, completeness)
    if low is None:
        return high
    low_table = low.weapon_sub_stat if slot is S.WEAPON else low.sub_stat
    return completeness_value(low_table[stage], high, completeness)


def rare_stat_value(rare, level):
    """レアステータスの値（率または実数）。レベルごとの値（`RareStat.level_values`）があればそれ。"""
    by_level = dict(rare.level_values)
    if level in by_level:
        return by_level[level]
    return round(rare.base_value * RARE_STAT_LEVEL_SCALE.get(level, 1.0), 6)


# --------------------------------------------------------------------------
# 選択可能なもの（＝最適化の探索空間）
# --------------------------------------------------------------------------

# 「1種出現しない」規則を受ける段（極のステータス1・2）で使う。
# メインステータスと部位の組み合わせごとに、1種類だけ出現しないステータスが決まっている。
# **武器にはこの規則が無い**ので、武器の行は持たない。
EXCLUDED_SUB_STAT = {
    "strength": {
        S.HEAD: SubStat.VERSATILITY,
        S.BODY: SubStat.LUCK,
        S.ARMS: SubStat.FAST,
        S.LEGS: SubStat.MASTERY,
        S.EARRING: SubStat.MASTERY,
        S.NECKLACE: SubStat.FAST,
        S.RING: SubStat.LUCK,
        S.BRACELET_LEFT: SubStat.CRIT,
        S.BRACELET_RIGHT: SubStat.CRIT,
        S.CHARM: SubStat.VERSATILITY,
    },
    "agility": {
        S.HEAD: SubStat.FAST,
        S.BODY: SubStat.MASTERY,
        S.ARMS: SubStat.CRIT,
        S.LEGS: SubStat.CRIT,
        S.EARRING: SubStat.FAST,
        S.NECKLACE: SubStat.MASTERY,
        S.RING: SubStat.VERSATILITY,
        S.BRACELET_LEFT: SubStat.VERSATILITY,
        S.BRACELET_RIGHT: SubStat.LUCK,
        S.CHARM: SubStat.LUCK,
    },
    "intellect": {
        S.HEAD: SubStat.CRIT,
        S.BODY: SubStat.CRIT,
        S.ARMS: SubStat.VERSATILITY,
        S.LEGS: SubStat.LUCK,
        S.EARRING: SubStat.VERSATILITY,
        S.NECKLACE: SubStat.LUCK,
        # 指輪・腕輪-右は器用さ（スタレゾふぁん！「武器･装備入手方法と強化まとめ」の表。以前は万能としていた）
        S.RING: SubStat.MASTERY,
        S.BRACELET_LEFT: SubStat.FAST,
        S.BRACELET_RIGHT: SubStat.MASTERY,
        S.CHARM: SubStat.FAST,
    },
}

# 虚妄・レイド武器のステータス1・2。**ジョブの型だけ**で決まり、部位には依らない。
# ここに載っていない型の装備は組めない（黙って 0 にならないよう例外にする）。
FIXED_SUB_STATS = {
    "frost_mage_icicle":    (SubStat.CRIT, SubStat.LUCK),
    "frost_mage_frostbeam": (SubStat.FAST, SubStat.MASTERY),
    "twin_striker_crimson": (SubStat.CRIT, SubStat.FAST),
    # 双炎型は「セット効果のある装備は幸運と器用さ」（maxroll の双炎型ガイド）
    "twin_striker_formless": (SubStat.LUCK, SubStat.MASTERY),
}

# レイド武器のレアステータスの候補。**型ごとの5種のうち1つ**を選んで付ける。
JOB_RARE_STAT_CHOICES = {
    "frost_mage_icicle": (          # 氷牙型
        RAID_INTELLECT_UP, RAID_MATK_UP, RAID_DAMAGE_UP,
        RAID_ICE_BONUS, RAID_CRIT_DAMAGE_UP,
    ),
    "frost_mage_frostbeam": (       # 霜天型
        RAID_INTELLECT_UP, RAID_MATK_UP, RAID_DAMAGE_UP,
        RAID_ICE_BONUS, RAID_CHANT_SPEED_UP,
    ),
    "twin_striker_crimson": (       # 炎舞型
        RAID_STRENGTH_UP, RAID_ATK_UP, RAID_DAMAGE_UP,
        RAID_FIRE_BONUS, RAID_CRIT_DAMAGE_UP,
    ),
    "twin_striker_formless": (      # 双炎型（物理ダメージ+8% は RAID_DAMAGE_UP）
        RAID_STRENGTH_UP, RAID_ATK_UP, RAID_DAMAGE_UP,
        RAID_FIRE_BONUS, RAID_LUCK_DAMAGE_UP,
    ),
}


# 蒼海・暁光の武器改造の④（型ごとの3種のうち1つ）。①②は `WEAPON_MOD_COMMON`、③は `JOB_RARE_STAT_CHOICES`
JOB_WEAPON_MOD4_CHOICES = {
    "frost_mage_icicle": (MOD_MAGIC_AMP, MOD_PERMA_ICE_AMP, MOD_ICICLE_LUCKY_AMP),        # 氷牙型
    "frost_mage_frostbeam": (MOD_MAGIC_AMP, MOD_PERMA_ICE_AMP, MOD_FROSTBEAM_DOT_AMP),    # 霜天型
    "twin_striker_crimson": (MOD_PHYSICAL_AMP, MOD_CRIMSON_MASTERY_AMP, MOD_CRIMSON_IGNITION_AMP),  # 炎舞型
    "twin_striker_formless": (MOD_PHYSICAL_AMP, MOD_FORMLESS_LUCKY_AMP, MOD_FORMLESS_GEAR_AMP),     # 双炎型
}

# S2 の蒼海（Lv100〜180）の4つの効果。選ぶ形ではなく型で決まっている（ゲーム内で確認）。
# 炎舞型は ①② 推奨ステータス（会心・ファスト）+6%・③ 会心ダメージ+15%・④ 物理増強+4%
S2_SOUKAI_MODS = {
    "twin_striker_crimson": (MOD_CRIT, MOD_FAST, RAID_CRIT_DAMAGE_UP, MOD_PHYSICAL_AMP),
    # 双炎型はゲーム内で確かめていない（仮）。炎舞型と同じ形で、①② 双炎型の推奨ステータス（幸運・器用さ）+6%・
    # ③ 炎舞型の会心ダメージ+15% にあたる幸運の一撃倍率+20%（レイド武器の型ごとの候補の双炎型の分）・④ 物理増強+4%
    "twin_striker_formless": (MOD_LUCK, MOD_MASTERY, RAID_LUCK_DAMAGE_UP, MOD_PHYSICAL_AMP),
}

# 武器改造の枠の数（①〜④）
WEAPON_MOD_SLOTS = 4


def fixed_weapon_mods(kind, level, job_id=None):
    """武器改造の4つが型で決まっている装備（S2 の蒼海）ならその4つ、選ぶ装備なら None。

    `job_id` が None なら、決まっているかどうかだけを見る（決まっていれば空のタプル）。
    """
    from game_data.equipment.equipment_kind import equipment_kind

    kind = equipment_kind(kind)
    if kind.name != "soukai" or level_values(kind, level).season != "s2":
        return None
    if job_id is None:
        return ()
    try:
        return S2_SOUKAI_MODS[job_id]
    except KeyError:
        raise ValueError(
            f"S2_SOUKAI_MODS に型 {job_id!r} の S2 の蒼海の効果が無い。 available: {sorted(S2_SOUKAI_MODS)}"
        ) from None


def weapon_mod_choices(position, job_id=None, kind=None, level=None):
    """武器改造の枠（0 始まり。0・1＝①②、2＝③、3＝④）に選べる効果。

    ③④は型で決まる。`job_id` が None なら全部の型の候補を返す（型の分からない検証用）。
    `kind`/`level` を渡すと、効果が型で決まっている装備（S2 の蒼海）ではその1つだけを返す。
    """
    if kind is not None and level is not None:
        fixed = fixed_weapon_mods(kind, level, job_id)
        if fixed:
            if not 0 <= position < WEAPON_MOD_SLOTS:
                raise ValueError(f"武器改造の枠は 0〜{WEAPON_MOD_SLOTS - 1}: {position!r}")
            return (fixed[position],)
    if position in (0, 1):
        return WEAPON_MOD_COMMON
    if position == 2:
        if job_id is None:
            return RAID_RARE_STATS_ALL
        return job_rare_stat_choices(job_id)
    if position == 3:
        if job_id is None:
            return tuple(dict.fromkeys(m for ms in JOB_WEAPON_MOD4_CHOICES.values() for m in ms))
        try:
            return JOB_WEAPON_MOD4_CHOICES[job_id]
        except KeyError:
            raise ValueError(
                f"JOB_WEAPON_MOD4_CHOICES に型 {job_id!r} の武器改造④の候補が無い。"
                f" available: {sorted(JOB_WEAPON_MOD4_CHOICES)}"
            ) from None
    raise ValueError(f"武器改造の枠は 0〜{WEAPON_MOD_SLOTS - 1}: {position!r}")


def excluded_sub_stat(slot, main_stat):
    """その部位/メインステータスで出現しないステータス（無ければ None）。

    武器には規則そのものが無いので常に None を返す。
    """
    return EXCLUDED_SUB_STAT.get(main_stat, {}).get(slot)


# ジョブの型 → クラス（同じクラスの2つの型）。S4 の金品質の極の武器のステータス1・2に使う
JOB_CLASSES = {
    "frost_mage_icicle": "frost_mage",
    "frost_mage_frostbeam": "frost_mage",
    "twin_striker_crimson": "twin_striker",
    "twin_striker_formless": "twin_striker",
}


def class_weapon_sub_stat_pairs(job_id):
    """S4 の金品質の極の武器に出るステータス1・2の組（そのクラスの2つの型の推奨ステータスの組だけ）。

    スタレゾふぁん！「武器･装備入手方法と強化まとめ」: 「金品質武器の進化ステータスには、クラスが持つ2種類の型の
    推奨ステータスの組み合わせのみ出現します」（シールドファイターなら 会心・器用さ／ファスト・器用さ）。紫品質は
    ランダム、クラフト（匠）は自由。推奨ステータスはレイド装備の固定サブステータス（`FIXED_SUB_STATS`）と同じとし、
    どちらがステータス1に来るかは分からないので両方の順を許す（仮）。
    """
    try:
        cls = JOB_CLASSES[job_id]
    except KeyError:
        raise ValueError(
            f"JOB_CLASSES に型 {job_id!r} のクラスが無い（S4 の極の武器を組むには登録が必要）。"
            f" available: {sorted(JOB_CLASSES)}"
        ) from None
    pairs = []
    for other, other_cls in JOB_CLASSES.items():
        if other_cls != cls:
            continue
        first, second = fixed_sub_stats(other)
        for pair in ((first, second), (second, first)):
            if pair not in pairs:
                pairs.append(pair)
    return tuple(pairs)


def weapon_sub_stat_pairs(kind, slot, level, quality, job_id):
    """ステータス1・2が組で決まる装備なら、その組の一覧（S4 の金品質の極の武器）。決まらなければ None。"""
    if (kind.name != "kyoku" or slot is not S.WEAPON or quality != "gold" or job_id is None
            or level_values(kind, level).season != "s4"):
        return None
    return class_weapon_sub_stat_pairs(job_id)


def fixed_sub_stats(job_id):
    """虚妄・レイド武器のステータス1・2（ジョブの型で固定される組）。"""
    try:
        return FIXED_SUB_STATS[job_id]
    except KeyError:
        raise ValueError(
            f"FIXED_SUB_STATS に型 {job_id!r} の固定サブステータスが無い"
            "（虚妄/レイド武器を組むには登録が必要）。"
            f" available: {sorted(FIXED_SUB_STATS)}"
        ) from None


def job_rare_stat_choices(job_id):
    """レイド武器のレアステータスの候補（ジョブの型で決まる5種）。"""
    try:
        return JOB_RARE_STAT_CHOICES[job_id]
    except KeyError:
        raise ValueError(
            f"JOB_RARE_STAT_CHOICES に型 {job_id!r} のレアステータス候補が無い"
            "（レイド武器を組むには登録が必要）。"
            f" available: {sorted(JOB_RARE_STAT_CHOICES)}"
        ) from None


def allowed_sub_stats(kind, stage, slot, main_stat):
    """その段に選べるステータスの一覧。

    「1種出現しない」規則を受けるのは `kind.restricted_stages`（極のステータス1・2）だけ。
    ステータス3は種別を問わず、匠のステータス1も、武器のすべての段も5種から選べる。
    """
    if stage not in kind.restricted_stages:
        return ALL_SUB_STATS

    excluded = excluded_sub_stat(slot, main_stat)
    return tuple(s for s in ALL_SUB_STATS if s is not excluded)


def allowed_rare_stats(slot, main_stat, level, kind=None, job_id=None):
    """その部位/メインステータス/レベルで選べるレアステータスの一覧。

    レイド武器だけは候補が**ジョブの型**で決まる（部位/メインステータス/レベルに依らない）
    ので、`kind` と `job_id` を渡したときだけそちらの5種を返す。型が分からない
    （`job_id is None`）ときは絞り込めないので空を返す。
    """
    if kind is not None and kind.rare_stat_source == RARE_JOB_CHOICE:
        return () if job_id is None else job_rare_stat_choices(job_id)
    if kind is not None and kind.rare_stat_source in (RARE_NONE, RARE_WEAPON_MODS):
        return ()       # 付かない（蒼海・暁光は `Equipment.mods` に4つ。`weapon_mod_choices`）
    return tuple(r for r in RARE_STATS if r.allows(slot, main_stat, level))


def allowed_gems(slot, rarity=None, season=None, only_season=False, include_test=False):
    """その部位に埋め込めるジェムの一覧。

    `rarity`（"red"/"gold"/"purple"/"blue"）を渡すとそのレアリティだけに絞る。
    `season`（シーズンの id）を渡すと、そのシーズンのジョブが着けられるもの（そのシーズンと過去のシーズンの
    ジェム）に絞る。`only_season` ならそのシーズンのジェムだけ（最適化の候補。過去のシーズンのジェムは同じ効果の
    今のシーズンのものに値で負けるので）。省略すると全シーズン。
    等級（通常/精/極）は部位に依らないので、こちらは `Gem.grade_names()` から取る。
    ゲームに無いテスト用のジェム（`Gem.test_only`）は `include_test` のときだけ返す（GUI・最適化には出さない）。
    """
    return tuple(
        g for g in GEMS
        if g.allows(slot) and (include_test or not g.test_only) and (rarity is None or g.rarity == rarity)
        and (season is None or (g.season == season if only_season else g.usable_in(season)))
    )
