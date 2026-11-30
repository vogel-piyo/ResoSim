from dataclasses import dataclass


@dataclass
class CharacterStat:
    """装備などの基本ステータス"""

    # 3つのうちのどれかがそのジョブのメインステータス。（例：フロストメイジは知力、ツインストライカーは筋力）
    strength: float = 315       # 筋力  対応ジョブの物理攻撃力を上昇させる。（ツインストライカーの攻撃力変換率: 0.6）
    agility: float = 315        # 敏捷　ジョブに関わらず、敏捷1ポイント毎に0.8のファストが上昇する。
    intellect: float = 315      # 知力　対応ジョブの魔法攻撃力を上昇させる。（フロストメイジの攻撃力変換率: 0.5）
    strength_up: float = 0       # 筋力アップ
    agility_up: float = 0        # 敏捷アップ
    intellect_up: float = 0      # 知力アップ

    # ジョブによって計算に使われる攻撃力が異なる（フロストメイジ：魔法、 ツインストライカー：物理）
    # 物理or魔法攻撃力 = (筋力/敏捷/知力×(1+筋力/敏捷/知力アップ)×攻撃力変換率＋武器攻撃力＋モジュール攻撃力)×(1+攻撃力アップ)＋料理攻撃力
    atk: float = 0              # 物理攻撃力    
    atk_refinement: float = 0   # 精錬物理攻撃力
    atk_up: float = 0           # 物理攻撃力上昇

    atk_magic: float = 0        # 魔法攻撃力（リネーム予定 atk_magic → matk)
    matk_refinement: float = 0  # 精錬魔法攻撃力
    atk_magic_up: float = 0     # 魔法攻撃力上昇（リネーム予定 atk_magic_up → matk_up)

    atk_all_element: float = 0  # 全属性攻撃力（属性に関係なく使われる。）
    atk_fire_element: float = 0  # 火属性攻撃力（ジョブの対応する属性が使われる。フロストメイジ: 氷属性、ツインストライカー: 火属性）
    atk_ice_element: float = 0   # 氷属性攻撃力


    crit_raw: float = 0
    luck_raw: float = 0
    fast_raw: float = 0         # ツインストライカーの場合はファスト1%あたり、攻撃速度0.6%、詠唱速度1% が上昇するが、フロストメイジの場合はファスト1%あたり、攻撃速度0.2%、詠唱速度2% が上昇する。
    mastery_raw: float = 0      # ジョブの型によって器用さ1%あたりの効果が異なる。icecle: 氷属性ボーナスを0.65%上昇  crimson: 火属性ボーナスを0.72%上昇  他にはリキャスト加速、物理攻撃力上昇などがあり得る。
    # 
    versatility_raw: float = 0

    # 会心ダメージボーナス = 0.5＋アビリティ効果＋イマジン効果＋モジュール効果＋レイド武器効果
    dmg_crit: float = 0.5
    # 幸運の一撃ダメージ倍率 = (0.4＋幸運％×(0.25＋アビリティによる追加変換率)＋アビリティ効果＋モジュール効果＋レイド武器効果)×(1＋幸運の一撃最終ダメージ)
    # このフィールドは上式のうち「0.4＋アビリティ/モジュール/レイド武器の加算分」を持つ
    # （dmg_crit の 0.5 と同じ扱い）。幸運％×0.25 は StatCalculator.build_final が足す。
    dmg_luck: float = 0.4

    
    all_element_strength: float = 0
    all_element_bonus: float = 0

    # こちらも対応する属性のものが使われる。
    fire_element_strength: float = 0
    fire_element_bonus: float = 0
    ice_element_strength: float = 0
    ice_element_bonus: float = 0

    dmg_bonus: float = 0
    # 対ボスダメージ（装備のレアステータス）。対象がボスのときだけ dmg_bonus に足す（`StatCalculator.build_final`）
    boss_dmg_bonus: float = 0

    # 幸運発生時は、スキルに関するボーナスは無視されるためここで分ける。
    skill_dmg_bonus: float = 0
    skill_element_bonus: float = 0

    # 速度（ファスト由来以外の加算分）。装備のレアステータス「攻撃速度アップ」等の受け皿で、
    # StatCalculator.build_working がそのまま WorkingStat の同名フィールドへ写す。
    attack_speed_bonus: float = 0
    chant_speed_bonus: float = 0
    recast_speed_bonus: float = 0

    # 耐久力。HP の計算式
    # HP = (加算値 + 耐久力 × 変換率) × (1 + 乗算値)
    # の入力で、当面はシナリオから直接入力する（装備由来の値は下の
    # endurance_gear へ入るのでここには混ざらない）。変換率は Job.endurance_to_hp_rate、
    # 乗算値は WorkingStat.hp_up。算出は StatCalculator.build_final。
    endurance: float = 0

    # HP の式の「加算値」のうち、固定値（StatCalculator.HP_BASE）に上乗せされる分。
    # 装備のレアステータス「HP上限アップ」の集約先で、因子/アビリティは
    # WorkingStat.hp_bonus を modify_raw で直接積む。
    hp_bonus: float = 0

    # ↓ 装備が持つが、ダメージ計算では未使用のもの（保持のみ）
    season_strength: float = 0   # シーズン強度（DamageCalculator で未実装）
    defense: float = 0           # 物理/魔法防御力（未実装のため装備側も常に0）
    # 装備テーブル由来の耐久力（レベル別メインステータス×4.5／部位）。
    # 数値の裏取りが済むまで HP 計算には使わず、保持するだけ。
    endurance_gear: float = 0
    # 精錬防御力（防具の部位の精錬。`equipment/refinement.py`）。ダメージ計算では未使用（保持のみ）
    refinement_defense: float = 0

    #crit_bonus: float = 0
    #luck_bonus: float = 0
    #versatility_bonus: float = 0
    #mastery_bonus: float = 0
