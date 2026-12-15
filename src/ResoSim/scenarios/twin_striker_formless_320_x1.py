"""S4 の双炎型・極320（金）・3分間の実測（2026-12-14 の2つめ。特異点X1）を、実測で押した順と時刻のまま回すもの。

ビルドは `twin_striker_formless_320`（1つめの測定）と同じで、違いは **因子の特異点X2 を特異点X1（G2）に替えた**ことと、
心相晶のレベル（シーズンレベル）が 65（1つめは 64）であることだけ（`measured_builds/s4_formless_3min_320_x1.json`。ゲーム内で確認）。
特異点X2 が無いので、アクススパイラルのスタミナの消費は半分にならない。通常攻撃（ブレイズスイング）は押していない。
操作の間に何も押していない時間がある。

対象・押し方は1つめの測定と同じ形（`twin_striker_formless_320` の docstring）。**この測定はバフの付いた時刻の記録がダメージより1.48秒早い**
（`BUFF_LOG_OFFSET`。ムークスカウト・バーニングギア・累勢ブラストのバフで、付いた時刻に1.47〜1.51秒を足すと消えた時刻までちょうど効果時間。
イラプションの発動元の記録も1.41〜1.57秒早い）。

`PRESSES` は ZDPS の CSV（`Encounter_43_*`）から作った: 各手の目印は1つめの測定と同じ（ヒットのまとまりの最初・
バフの付いた時刻＋`BUFF_LOG_OFFSET`）。ヒットの無いアクススパイラル（3回）も1つめの測定と同じく目印 `use` で入れてある。
クリムゾンブロウへの派生は計算の規則のまま（1つめの測定と同じ）で、Soaring Flame の26回がすべて計算と0.4秒以内で合う。
以前は派生を実測の手で起こしていて、最初のギアの約1.4秒後の派生をブラックランドフォックスの使用と同じ時刻と見ていたが、
その時刻に使っていたのはヒットの無いアクススパイラルだった。
"""

from scenarios import twin_striker_formless_320 as first
from scenarios.scenario import Scenario
from scenarios.targets import MEASURED_TARGET

BUILD_JSON = first.BUILD_JSON.with_name("s4_formless_3min_320_x1.json")

# バフの記録がダメージの記録より早い秒数
BUFF_LOG_OFFSET = 1.48

# (実測の目印の時刻, スキル[, 目印の種類＝hit/end/imagine。省略は hit])。end/imagine の時刻は BUFF_LOG_OFFSET を足したもの
PRESSES = (
    (0.0, 'wrath_axe'), (0.423, 'wrath_axe+'), (1.318, 'wrath_axe+'), (1.871, 'wrath_axe+'), (2.324, 'axe_spiral', 'use'), (2.765, 'twin_rush'),
    (3.409, 'spiral_blow'), (3.982, 'twin_rush'), (4.974, 'burning_gear', 'end'), (5.445, 'muku_scout', 'imagine'),
    (6.155, 'blackland_fox', 'imagine'), (6.414, 'axe_spiral', 'use'), (6.888, 'crimson_blow'), (7.783, 'crimson_blow'), (8.347, 'spiral_blow'),
    (8.851, 'wrath_axe'), (9.173, 'wrath_axe+'), (9.977, 'wrath_axe+'), (10.39, 'wrath_axe+'), (11.115, 'axe_spiral'),
    (12.665, 'twin_rush'), (13.158, 'spiral_blow'), (14.543, 'twin_rush'), (15.115, 'crimson_blow'),
    (15.848, 'crimson_blow'), (16.412, 'wrath_axe'), (16.744, 'wrath_axe+'), (17.468, 'wrath_axe+'), (17.97, 'wrath_axe+'),
    (18.774, 'axe_spiral'), (19.528, 'spiral_blow'), (20.377, 'twin_rush'), (22.706, 'spiral_blow'),
    (23.269, 'crimson_blow'), (24.003, 'crimson_blow'), (24.656, 'wrath_axe'), (24.908, 'wrath_axe+'),
    (25.711, 'wrath_axe+'), (26.214, 'wrath_axe+'), (27.027, 'axe_spiral'), (28.406, 'spiral_blow'), (28.979, 'twin_rush'),
    (31.542, 'spiral_blow'), (32.105, 'twin_rush'), (32.738, 'wrath_axe'), (33.14, 'wrath_axe+'), (33.945, 'wrath_axe+'),
    (34.518, 'wrath_axe+'), (35.33, 'axe_spiral'), (35.764, 'burning_gear', 'end'), (36.618, 'crimson_blow'),
    (37.424, 'crimson_blow'), (38.218, 'axe_spiral'), (39.466, 'spiral_blow'), (40.029, 'twin_rush'),
    (40.512, 'crimson_blow'), (41.236, 'crimson_blow'), (41.809, 'wrath_axe'), (42.06, 'wrath_axe+'),
    (42.875, 'wrath_axe+'), (43.368, 'wrath_axe+'), (44.021, 'spiral_blow'), (44.514, 'twin_rush'), (46.677, 'spiral_blow'),
    (47.25, 'crimson_blow'), (47.985, 'crimson_blow'), (49.111, 'axe_spiral'), (50.589, 'wrath_axe'),
    (50.841, 'wrath_axe+'), (51.655, 'wrath_axe+'), (52.138, 'wrath_axe+'), (52.711, 'twin_rush'), (53.194, 'spiral_blow'),
    (55.465, 'axe_spiral'), (57.536, 'spiral_blow'), (58.099, 'crimson_blow'), (58.762, 'twin_rush'), (59.244, 'wrath_axe'),
    (59.567, 'wrath_axe+'), (60.453, 'wrath_axe+'), (60.935, 'wrath_axe+'), (61.82, 'crimson_blow'),
    (62.463, 'spiral_blow'), (64.715, 'twin_rush'), (65.896, 'spiral_blow'), (68.114, 'burning_gear', 'end'),
    (68.476, 'crimson_blow'), (69.281, 'crimson_blow'), (69.764, 'wrath_axe'), (70.106, 'wrath_axe+'), (70.9, 'wrath_axe+'),
    (71.463, 'wrath_axe+'), (71.946, 'twin_rush'), (72.516, 'spiral_blow'), (75.245, 'spiral_blow'), (77.094, 'axe_spiral'),
    (78.956, 'twin_rush'), (79.518, 'wrath_axe'), (79.769, 'wrath_axe+'), (80.593, 'wrath_axe+'), (81.167, 'wrath_axe+'),
    (81.649, 'crimson_blow'), (82.463, 'crimson_blow'), (83.107, 'spiral_blow'), (83.6, 'twin_rush'),
    (85.791, 'axe_spiral'), (87.575, 'muku_scout', 'imagine'), (88.265, 'blackland_fox', 'imagine'),
    (89.191, 'spiral_blow'), (89.835, 'twin_rush'), (90.397, 'crimson_blow'), (90.971, 'wrath_axe'), (91.292, 'wrath_axe+'),
    (92.167, 'wrath_axe+'), (92.66, 'wrath_axe+'), (93.484, 'crimson_blow'), (94.208, 'spiral_blow'), (94.771, 'twin_rush'),
    (95.757, 'axe_spiral'), (97.306, 'spiral_blow'), (97.938, 'crimson_blow'), (98.742, 'crimson_blow'),
    (99.326, 'wrath_axe'), (99.717, 'wrath_axe+'), (100.53, 'wrath_axe+'), (101.103, 'wrath_axe+'), (101.554, 'axe_spiral', 'use'),
    (102.045, 'burning_gear', 'end'), (102.63, 'crimson_blow'), (103.112, 'twin_rush'), (103.747, 'crimson_blow'),
    (104.552, 'axe_spiral'), (105.768, 'crimson_blow'), (106.583, 'crimson_blow'), (107.165, 'twin_rush'),
    (107.558, 'wrath_axe'), (107.97, 'wrath_axe+'), (108.694, 'wrath_axe+'), (109.187, 'wrath_axe+'),
    (109.866, 'spiral_blow'), (111.027, 'axe_spiral'), (112.116, 'crimson_blow'), (112.696, 'twin_rush'),
    (113.346, 'crimson_blow'), (113.983, 'spiral_blow'), (115.997, 'wrath_axe'), (116.319, 'wrath_axe+'),
    (117.124, 'wrath_axe+'), (117.598, 'wrath_axe+'), (118.159, 'twin_rush'), (118.641, 'spiral_blow'),
    (119.374, 'crimson_blow'), (120.107, 'crimson_blow'), (120.842, 'axe_spiral'), (122.141, 'spiral_blow'),
    (123.996, 'wrath_axe'), (124.324, 'wrath_axe+'), (125.219, 'wrath_axe+'), (125.701, 'wrath_axe+'),
    (126.365, 'twin_rush'), (126.929, 'spiral_blow'), (128.084, 'axe_spiral'), (129.633, 'crimson_blow'),
    (130.508, 'crimson_blow'), (131.15, 'spiral_blow'), (132.274, 'burning_gear', 'end'), (132.518, 'wrath_axe'),
    (132.839, 'wrath_axe+'), (133.583, 'wrath_axe+'), (134.065, 'wrath_axe+'), (135.11, 'twin_rush'),
    (136.156, 'crimson_blow'), (136.885, 'crimson_blow'), (137.534, 'spiral_blow'), (139.315, 'twin_rush'),
    (139.947, 'crimson_blow'), (140.752, 'crimson_blow'), (141.395, 'spiral_blow'), (141.797, 'wrath_axe'),
    (142.129, 'wrath_axe+'), (142.934, 'wrath_axe+'), (143.415, 'wrath_axe+'), (144.151, 'axe_spiral'),
    (145.485, 'spiral_blow'), (146.03, 'twin_rush'), (148.142, 'spiral_blow'), (148.786, 'crimson_blow'),
    (149.51, 'crimson_blow'), (150.325, 'wrath_axe'), (150.647, 'wrath_axe+'), (151.371, 'wrath_axe+'),
    (151.853, 'wrath_axe+'), (152.648, 'axe_spiral'), (154.045, 'spiral_blow'), (154.598, 'twin_rush'),
    (157.295, 'spiral_blow'), (158.171, 'twin_rush'), (158.734, 'wrath_axe'), (159.055, 'wrath_axe+'),
    (159.962, 'wrath_axe+'), (160.445, 'wrath_axe+'), (161.261, 'axe_spiral'), (162.95, 'crimson_blow'),
    (163.776, 'crimson_blow'), (164.604, 'burning_gear', 'end'), (164.925, 'twin_rush'), (165.494, 'crimson_blow'),
    (166.208, 'crimson_blow'), (166.863, 'spiral_blow'), (167.355, 'wrath_axe'), (167.676, 'wrath_axe+'),
    (168.411, 'wrath_axe+'), (168.905, 'wrath_axe+'), (169.795, 'muku_scout', 'imagine'),
    (170.495, 'blackland_fox', 'imagine'), (171.077, 'axe_spiral'), (172.394, 'spiral_blow'), (172.877, 'twin_rush'),
    (175.068, 'spiral_blow'), (175.965, 'twin_rush'), (176.535, 'crimson_blow'), (177.275, 'crimson_blow'),
    (177.755, 'wrath_axe'), (178.067, 'wrath_axe+'), (178.871, 'wrath_axe+'), (179.365, 'wrath_axe+'),
    (179.936, 'spiral_blow'),
)

# 最初のヒットの前に獲得していた双炎ランクの数（`twin_striker_formless_320.RANK_GAINS_AT_START`）。この測定は0で合う
RANK_GAINS_AT_START = 0


def build_character():
    return first.build_character(BUILD_JSON)


def setup(simulator):
    first.setup(simulator, BUILD_JSON, RANK_GAINS_AT_START)


def rotation():
    return first.rotation(PRESSES)


SCENARIO = Scenario(
    id="s4_twin_striker_formless_320_x1",
    display_name="Twin Striker (Formless, S4・極320 金・特異点X1・3分間の実測の押し方)",
    build=build_character,
    rotation=rotation,
    setup=setup,
    duration=180,
    target=MEASURED_TARGET,
)
