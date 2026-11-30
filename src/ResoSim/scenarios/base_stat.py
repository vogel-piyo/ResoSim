from game_data.character_stat import CharacterStat


# 装備システムを使わないシナリオ用の共通ステータス。
# 装備由来のフラット値/倍率が定数として畳み込まれた状態のもの（実際に装備を組む場合は
# 下の BARE_STAT + EquipmentSet を使う）。
BASE_STAT = CharacterStat(
    intellect=4548,
    atk_magic=205 + 55,     # 装備由来のフラットボーナス（装備システム未実装のため定数のまま）
    atk_magic_up=0.06,      # 装備由来の倍率（同上）
    atk_refinement=704,
    matk_refinement=704,    # atk_refinement の魔法版（フロストメイジ用。同じダミー値）
    atk=205 + 55,           # atk_magic の物理版（ツインストライカー用。同じダミー値）
    atk_up=0.06,
    dmg_crit=0.84,
    dmg_luck=0.4,           # 基礎値のみ（アビリティ等による加算分が分かったらここに足す）
    atk_all_element=120,
    atk_fire_element=40,
    atk_ice_element=40,
    crit_raw=12018,
    luck_raw=14992,
    mastery_raw=286,        # 器用
    versatility_raw=1908,   # 万能
    endurance=30000,        # 耐久力（HP の計算に使う。当面は直接入力）
)


# 装備システムを使うシナリオ用。**装備由来の値を一切含まない**素のステータスで、
# ここに CharacterBuilder.equip(...) の寄与が足し込まれる。
# 会心/幸運ダメージは装備のステータス項目に無い（レアステータス扱い）ので、
# キャラクター固有の基礎値としてここに置いてある。
# 属性攻撃力は装備のステータスに含まれていないため、装備からは加算されず 0 のままになる。
# 精錬値（atk_refinement/matk_refinement）は部位の精錬（CharacterBuilder.refinement）から入る。
BARE_STAT = CharacterStat(
    dmg_crit=0.5,
    dmg_luck=0.4,
    # 装備の耐久力は endurance_gear へ入る（HP 計算には使わない）ので、
    # HP 用の耐久力はここで直接入力する。
    endurance=30000,
)
