"""ビルド編集画面の配置（ゲーム内の画面を写したもの）。

**アビリティツリー**: 炎舞（S4）のゲーム内のアビリティ画面のスクリーンショット（スタレゾふぁん！の炎舞型ビルド
ガイドに載っている大陸版の画面）からノードの位置を読み取った。座標は列（0〜7。画面の左から）と縦の位置
（画面の幅を800としたときのピクセル。最上部の紋章が64）。画面は上から下へ伸び、右端の◇1・◇2の間で
前半と後半が分かれる。S3 の炎舞の木も同じノード（id が同じ）なので同じ配置を使う。
双炎型の木は同じガイドの双炎型版（https://blueprotocol-fan.com/bpsr-twinstriker-formless-build-guide/ の
「ツインストライカー「双炎型」アビリティツリー」。S3 の画面を2枚縦に並べたもの）から、ノードの位置と線のつながりを
読み取って id に当てた（アイコン 盾＝耐久力・鉄アレイ＝筋力・剣＝火属性攻撃力。59ノードすべてが線のつながりで一意に決まる）。
縦の位置は画面の行を 96 刻みにした。ほかの木は `auto_ability_layout` が深さで並べる（ゲームの配置とは違う）。

**祈願心相晶**（S4）: ゲーム内の心相儀の画面（同じガイドの「属性交響」のスクリーンショット）から、骨格の
11段（`factor_patterns/oath.py`）の位置を読み取った。固有効果が中央で、そこから左下→左上→上→右上→
右下→下中央と反時計回りに因子の枠と効果のノードが並び、最下段が最終ノード。分岐の選択肢は直前の因子の枠の
外側に小さく並ぶ（画面の座標は1920×1080）。4択の分岐（幻滅の崩壊の A）は画面を見ていないので、3つめ・4つめの
位置は仮に決めた。選択肢の並び（どの位置が何番目の選択肢か）は夢幻アローレインのゲーム画面で確かめた:
分岐A は下が1つめ・上が2つめ、分岐B は恒常性の上側で左が1つめ・右が2つめ（3択なら左下が3つめ）、分岐C は右上が
特異点・左上が第六感、分岐E は右が1つめ・左が2つめ。最終ノードへは分岐E の選択肢からだけ線がつながる。
投影によってはこの規則から外れる（`OATH_OPTION_OVERRIDES`。ゲーム画面で確かめた）。

出典の画像（スタレゾふぁん！ https://blueprotocol-fan.com/bpsr-crimson-guide/ に載っているもの）:
- アビリティ: https://blueprotocol-fan.com/wp-content/uploads/2026/09/S4炎舞アビリティツリー.webp
- 心相儀: https://blueprotocol-fan.com/wp-content/uploads/2026/11/S4炎舞祈愿心相仪属性交响.webp
（画像はリポジトリに入れていない。読み直すときは 800 幅に縮めた版に格子を引くと列と縦の位置が読みやすい）
"""

ABILITY_COLUMNS = 8
ABILITY_EMBLEM = (3.0, 64)
# 前半と後半の境（◇の位置）
ABILITY_HALF_MARKERS = ((1, 667), (2, 763))

CRIMSON_ABILITY_LAYOUT = {
    # 前半
    "crimson_endurance_1_1": (2, 160),
    "crimson_endurance_1_2": (3, 160),
    "crimson_endurance_1_3": (4, 160),
    "crimson_burning_charge": (2, 256),
    "crimson_raging_flame_edge_2": (3, 256),
    "crimson_falling_flame_dance_first": (4, 256),
    "crimson_strength_flame_armor_break": (1, 352),
    "crimson_strength_raging_flame_edge_2": (2, 352),
    "crimson_fire_atk_raging_flame_edge_2": (4, 352),
    "crimson_fire_atk_falling_flame_dance_first": (5, 352),
    "crimson_flame_armor_break": (0, 448),
    "crimson_endurance_2_1": (3, 448),
    "crimson_endurance_flame_focus": (6, 448),
    "crimson_soul_flame": (2, 480),
    "crimson_impact_combo": (5, 480),
    "crimson_endurance_flame_armor_break": (1, 544),
    "crimson_ending_flame": (3, 544),
    "crimson_flame_focus": (6, 544),
    "crimson_endurance_soul_flame": (2, 592),
    "crimson_raging_flame_edge_1": (4, 592),
    "crimson_endurance_impact_combo": (5, 592),
    "crimson_strength_multi_flame_slash": (0, 640),
    "crimson_strength_flame_contract": (3, 640),
    "crimson_strength_flame_area_spirit_fire": (7, 640),
    "crimson_flame_breaking_slash": (1, 693),
    "crimson_fire_atk_flame_focus": (6, 693),
    "crimson_multi_flame_slash": (0, 744),
    "crimson_flame_secret_art": (2, 744),
    "crimson_flame_contract": (3, 744),
    "crimson_flame_area_haste": (5, 744),
    # 後半
    "crimson_endurance_3_1": (1, 840),
    "crimson_strength_3_1": (2, 840),
    "crimson_endurance_3_2": (4, 840),
    "crimson_strength_3_2": (5, 840),
    "crimson_falling_flame_dance_second": (6, 840),
    "crimson_flame_area_spirit_fire": (7, 840),
    "crimson_fire_atk_burn_attack": (1, 936),
    "crimson_cross_rush": (2, 936),
    "crimson_flame_crit": (3, 936),
    "crimson_flame_flash": (4, 936),
    "crimson_endurance_flame_acceleration": (6, 936),
    "crimson_endurance_spirit_fire_harvest": (7, 936),
    "crimson_burn_attack": (0, 1032),
    "crimson_endurance_4_1": (1, 1032),
    "crimson_endurance_4_2": (3, 1032),
    "crimson_flame_acceleration": (5, 1032),
    "crimson_spirit_fire_harvest": (6, 1032),
    "crimson_resolve": (0, 1128),
    "crimson_flame_chain": (2, 1128),
    "crimson_strength_4_1": (4, 1128),
    "crimson_strength_4_2": (6, 1128),
    "crimson_fire_atk_4_1": (1, 1224),
    "crimson_strength_eruption": (3, 1224),
    "crimson_fire_atk_4_2": (5, 1224),
    "crimson_inferno_mastery": (1, 1320),
    "crimson_eruption": (2, 1320),
    "crimson_fallen_flame_fate": (4, 1320),
    "crimson_flame_dance_ultimate": (5, 1320),
    "crimson_starfire": (6, 1320),
}

# 双炎型（S3 の木。S4 も同じノード）: 列 0〜6・行は 96 刻み（紋章は列3）。前半と後半の境は横一直線にならないので◇は出さない
FORMLESS_ABILITY_COLUMNS = 7
FORMLESS_ABILITY_LAYOUT = {
    "formless_endurance_flame_axe_pact": (2, 160),
    "flame_axe_pact": (2, 256),
    "formless_strength_flame_wheel_return": (1, 256),
    "flame_wheel_return": (1, 352),
    "formless_endurance_2": (2, 352),
    "formless_endurance_eruption_break": (4, 160),
    "eruption_break": (4, 256),
    "formless_endurance_crimson_blow": (4, 352),
    "formless_fire_atk_eruption_luck": (5, 352),
    "formless_endurance_spirit_fire_return": (0, 448),
    "flame_assault": (2, 448),
    "formless_strength_3": (3, 448),
    "crimson_blow": (4, 448),
    "eruption_luck": (5, 448),
    "spirit_fire_return": (1, 544),
    "formless_fire_atk_4": (2, 544),
    "double_inferno": (3, 544),
    "formless_endurance_crimson_blow_2": (4, 544),
    "formless_fire_atk_eruption_break_luck": (5, 544),
    "formless_strength_spirit_fire_harvest": (6, 544),
    "formless_strength_multi_flame_slash": (1, 640),
    "formless_endurance_5": (3, 640),
    "inferno": (4, 640),
    "eruption_break_luck": (5, 640),
    "multi_flame_slash": (0, 736),
    "formless_lucky_soul": (2, 736),
    "formless_endurance_6": (4, 736),
    "formless_fire_atk_6": (5, 736),
    "spirit_fire_harvest": (6, 736),
    "formless_fire_atk_jakumetsu": (0, 832),
    "formless_endurance_lucky_soul": (1, 832),
    "flare_burst_inferno": (3, 832),
    "formless_strength_formless_combo": (6, 832),
    "formless_strength_soul": (1, 928),
    "formless_strength_ending_flame": (2, 928),
    "ending_flame": (3, 928),
    "formless_strength_flare_burst": (4, 928),
    "eruption_combo": (5, 928),
    "formless_combo": (6, 928),
    "jakumetsu_hellfire": (0, 1024),
    "formless_endurance_strength_soul": (1, 1024),
    "formless_endurance_ending_flame": (3, 1024),
    "flare_burst_luck": (4, 1024),
    "formless_endurance_9": (5, 1024),
    "formless_endurance_eruption_lucky": (6, 1024),
    "formless_strength_burn_attack": (0, 1120),
    "supreme_battlefield": (1, 1120),
    "formless_endurance_10": (2, 1120),
    "eruption_flame": (4, 1120),
    "eruption_lucky": (6, 1120),
    "formless_strength_supreme": (1, 1216),
    "lucky_blade": (2, 1216),
    "hellfire_meteor": (3, 1216),
    "formless_strength_11": (5, 1216),
    "formless_fire_atk_starfire": (6, 1216),
    "burn_attack": (0, 1312),
    "burn_acceleration": (2, 1312),
    "eruption_mastery": (4, 1312),
    "starfire": (6, 1312),
}

# (配置, 列の数, 紋章の位置, 前半と後半の境の◇)
ABILITY_LAYOUTS = (
    (CRIMSON_ABILITY_LAYOUT, ABILITY_COLUMNS, ABILITY_EMBLEM, ABILITY_HALF_MARKERS),
    (FORMLESS_ABILITY_LAYOUT, FORMLESS_ABILITY_COLUMNS, ABILITY_EMBLEM, ()),
)


def auto_ability_layout(pattern):
    """配置を写していない木の仮の配置: 深さごとの行に、親の位置の平均の順で並べる。"""
    depth = {}

    def walk(node, d):
        if depth.get(node.id, -1) >= d:
            return
        depth[node.id] = d
        for child in node.children:
            walk(child, d + 1)

    for root in pattern.roots:
        walk(root, 0)
    rows = {}
    for node in pattern.nodes():
        rows.setdefault(depth.get(node.id, 0), []).append(node)
    layout, position = {}, {}
    width = max(len(r) for r in rows.values())
    for d in sorted(rows):
        row = rows[d]
        row.sort(key=lambda n: (
            sum(position.get(p.id, 0) for p in pattern.find_parents(n.id))
            / max(1, len(pattern.find_parents(n.id))), n.id,
        ))
        offset = (width - len(row)) / 2
        for i, node in enumerate(row):
            position[node.id] = offset + i
            layout[node.id] = (offset + i, 160 + 96 * d)
    return layout, width


def ability_layout(pattern):
    """`(配置 {node_id: (列, 縦)}, 列の数, 紋章の位置, 前半と後半の境の◇, ゲーム画面を写したか)`。"""
    ids = {node.id for node in pattern.nodes()}
    for layout, columns, emblem, half_markers in ABILITY_LAYOUTS:
        if ids <= set(layout):
            return dict(layout), columns, emblem, half_markers, True
    layout, width = auto_ability_layout(pattern)
    return layout, width, ABILITY_EMBLEM, (), False


# ---- 祈願心相晶 -------------------------------------------------------------
# 骨格の段 → 画面の座標（1920×1080）。kind: core=固有効果 / slot=因子の枠 / anchor=固定の効果 /
# branch=効果の分岐（options が選択肢の位置）/ capstone=最終ノード
OATH_CENTER = (850, 520)
OATH_STEPS = (
    dict(step="core", kind="core", at=OATH_CENTER),
    dict(step="sixth_sense_1", kind="slot", at=(650, 620)),
    dict(step="a", kind="branch", options=((550, 720), (550, 520), (455, 660), (455, 580))),
    dict(step="stasis", kind="slot", at=(650, 320)),
    dict(step="b", kind="branch", options=((550, 220), (750, 220), (550, 420))),
    dict(step="refinement", kind="anchor", at=(1050, 320)),
    dict(step="c", kind="slot_branch", options=((1150, 220), (950, 220))),
    dict(step="job_stasis", kind="slot", at=(1050, 620)),
    dict(step="d", kind="branch", options=((1150, 520), (1150, 720), (1245, 620))),
    dict(step="sixth_sense_2", kind="slot", at=(850, 720)),
    dict(step="e", kind="branch", options=((950, 820), (750, 820))),
    dict(step="capstone", kind="capstone", at=(850, 920)),
)
# 線でつなぐ順（ゲームの画面の線）。分岐は直前の段の因子の枠から選択肢へ線を引く
OATH_LINKS = (
    ("core", "sixth_sense_1"), ("sixth_sense_1", "stasis"), ("stasis", "refinement"),
    ("refinement", "job_stasis"), ("job_stasis", "sixth_sense_2"),
)
OATH_BRANCH_ANCHORS = {"a": "sixth_sense_1", "b": "stasis", "c": "refinement", "d": "job_stasis",
                       "e": "sixth_sense_2"}

# 投影ごとに選択肢の位置が既定（`OATH_STEPS` の options）と違う分岐: 投影の id → {段: 選択肢の位置（選択肢の順）}。
# ゲーム画面で確かめたもの（規則性から外れるものがある）:
# - 幻滅の崩壊: 分岐A は左に縦3つ（上から暴・幸・急）と下に1つ（精）。分岐B は左が連発・上が即発・右上がチャージ。
#   分岐C は特異点が上・第六感が右。分岐D は縦1列（上から蝕痕・毅然・弱体化）
# - 戦意激動: 分岐A が既定と逆（上が1つめ）
# - 累勢ブラスト: 分岐A は縦1列（上から破・詠・疾）
# - ステータスハーモニー: 分岐B は右上が余韻残響・左上が終章残響（残りの平弦余韻は左下）。分岐C は第六感と特異点が既定と逆
# - 累功の刻傷: 分岐A は縦1列（上から限界属性・限界攻速。限界詠唱はその下と仮に置いた）。分岐B は左が配置・上が力溜め・
#   右上が疾風。分岐C は第六感が上・特異点が右
_A_COLUMN_TOP, _A_COLUMN_MIDDLE, _A_COLUMN_BOTTOM = (530, 520), (530, 620), (530, 720)
_A_BELOW = (650, 735)
_B_LEFT, _B_UP, _B_UP_RIGHT = (535, 320), (650, 200), (760, 225)
_C_UP, _C_RIGHT = (1050, 200), (1165, 320)
OATH_OPTION_OVERRIDES = {
    "illusion_collapse": {
        # 選択肢の順: 精・急・幸・暴
        "a": (_A_BELOW, _A_COLUMN_BOTTOM, _A_COLUMN_MIDDLE, _A_COLUMN_TOP),
        # 連発・即発・チャージ
        "b": (_B_LEFT, _B_UP, _B_UP_RIGHT),
        # 特異点・第六感
        "c": (_C_UP, _C_RIGHT),
        # 蝕痕・毅然・弱体化
        "d": ((1170, 520), (1170, 620), (1170, 720)),
    },
    "battle_will": {
        "a": ((550, 520), (550, 720)),
    },
    "stacking_burst": {
        # 疾・詠・破
        "a": (_A_COLUMN_BOTTOM, _A_COLUMN_MIDDLE, _A_COLUMN_TOP),
    },
    "element_symphony": {
        # 平弦余韻・終章残響・余韻残響
        "b": ((550, 420), (550, 220), (750, 220)),
        # 特異点・第六感
        "c": ((950, 220), (1150, 220)),
    },
    "merit_marks": {
        # 限界詠唱・限界攻速・限界属性
        "a": (_A_COLUMN_BOTTOM, _A_COLUMN_MIDDLE, _A_COLUMN_TOP),
        # 配置・力溜め・疾風
        "b": (_B_LEFT, _B_UP, _B_UP_RIGHT),
        # 特異点・第六感
        "c": (_C_RIGHT, _C_UP),
    },
}
