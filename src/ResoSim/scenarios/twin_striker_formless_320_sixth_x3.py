"""S4 の双炎型・極320（金）・3分間の実測（2026-12-15。第六感X3・特異点X2）を、実測で押した順と時刻のまま回すもの。

ビルドは `twin_striker_formless_320_x2_lv65` の第六感X1 を**第六感X3（G2）に替えた**もの
（`measured_builds/s4_formless_3min_320_sixth_x3.json`）。第六感X1 が無いのでイラプションは必ず会心にならない。

対象・押し方は1つめの測定と同じ形（`twin_striker_formless_320` の docstring）。**この測定はバフの付いた時刻の記録がダメージより0.06秒早い**
（`BUFF_LOG_OFFSET`。ムークスカウト・バーニングギア・ブラックランドフォックスのバフで、付いた時刻に0.01〜0.10秒を足すと消えた時刻までちょうど効果時間）。

`PRESSES` は ZDPS の CSV（`Encounter_48_*`）から、特異点X1 の測定と同じ規則で作った
（同じ規則で特異点X1 の測定から作ると、その `PRESSES` と手・目印が同じになる）。クリムゾンブロウへの派生は計算の規則のままで、
Soaring Flame がすべて計算と0.5秒以内で合う。測定の前の獲得の数は0で合う。

この測定で第六感X3 の流星火がツインラッシュの1ヒットごとに出ることが分かった（X3 の流星火 68回＝ツインラッシュ 68ヒット。
`factors/twin_striker.SixthSenseX3`）。
"""

from scenarios import twin_striker_formless_320 as first
from scenarios.scenario import Scenario
from scenarios.targets import MEASURED_TARGET

BUILD_JSON = first.BUILD_JSON.with_name("s4_formless_3min_320_sixth_x3.json")

# バフの記録がダメージの記録より早い秒数
BUFF_LOG_OFFSET = 0.06

# (実測の目印の時刻, スキル[, 目印の種類＝hit/end/imagine/use。省略は hit])。end/imagine/use の時刻は BUFF_LOG_OFFSET を足したもの
PRESSES = (
    (0.0, 'spiral_blow'), (0.412, 'axe_spiral', 'use'), (0.805, 'twin_rush'), (1.277, 'wrath_axe'),
    (1.761, 'twin_rush'), (2.334, 'wrath_axe+'), (2.862, 'axe_spiral', 'use'), (3.368, 'wrath_axe+'),
    (3.86, 'crimson_blow'), (4.585, 'wrath_axe+'), (5.389, 'crimson_blow'), (6.222, 'burning_gear', 'end'),
    (6.714, 'muku_scout', 'imagine'), (7.423, 'blackland_fox', 'imagine'), (8.036, 'axe_spiral'),
    (10.318, 'crimson_blow'), (10.891, 'twin_rush'), (11.304, 'wrath_axe'), (11.867, 'crimson_blow'),
    (12.349, 'wrath_axe+'), (12.993, 'twin_rush'), (13.638, 'wrath_axe+'), (14.126, 'crimson_blow'),
    (14.763, 'wrath_axe+'), (15.497, 'crimson_blow'), (16.13, 'spiral_blow'), (16.784, 'axe_spiral'),
    (18.945, 'twin_rush'), (19.418, 'crimson_blow'), (20.312, 'crimson_blow'), (20.795, 'wrath_axe'),
    (21.277, 'spiral_blow'), (21.689, 'wrath_axe+'), (22.343, 'twin_rush'), (22.987, 'wrath_axe+'),
    (23.379, 'crimson_blow'), (24.043, 'wrath_axe+'), (24.846, 'crimson_blow'), (25.56, 'axe_spiral'),
    (27.701, 'twin_rush'), (28.274, 'spiral_blow'), (28.988, 'crimson_blow'), (29.871, 'crimson_blow'),
    (30.444, 'wrath_axe'), (30.767, 'wrath_axe+'), (31.64, 'wrath_axe+'), (32.056, 'twin_rush'), (32.704, 'wrath_axe+'),
    (33.348, 'spiral_blow'), (34.132, 'burning_gear', 'end'), (34.485, 'axe_spiral'), (36.698, 'crimson_blow'),
    (37.593, 'crimson_blow'), (38.167, 'twin_rush'), (38.568, 'wrath_axe'), (38.97, 'spiral_blow'),
    (39.483, 'wrath_axe+'), (40.296, 'wrath_axe+'), (40.688, 'wrath_axe+'), (42.447, 'axe_spiral'),
    (44.598, 'crimson_blow'), (45.162, 'twin_rush'), (45.816, 'crimson_blow'), (46.448, 'spiral_blow'),
    (47.746, 'wrath_axe'), (48.058, 'wrath_axe+'), (48.863, 'wrath_axe+'), (49.266, 'twin_rush'),
    (49.819, 'wrath_axe+'), (50.472, 'crimson_blow'), (51.187, 'crimson_blow'), (51.991, 'axe_spiral'),
    (53.972, 'spiral_blow'), (54.848, 'twin_rush'), (55.672, 'wrath_axe'), (56.004, 'wrath_axe+'),
    (56.888, 'wrath_axe+'), (57.38, 'wrath_axe+'), (58.104, 'spiral_blow'), (58.747, 'crimson_blow'),
    (59.873, 'axe_spiral'), (62.214, 'crimson_blow'), (62.848, 'twin_rush'), (63.412, 'spiral_blow'),
    (64.312, 'burning_gear', 'end'), (64.699, 'wrath_axe'), (65.136, 'crimson_blow'), (65.614, 'wrath_axe+'),
    (66.5, 'crimson_blow'), (67.062, 'twin_rush'), (67.546, 'spiral_blow'), (68.592, 'axe_spiral'),
    (70.744, 'crimson_blow'), (71.468, 'twin_rush'), (72.121, 'crimson_blow'), (72.765, 'spiral_blow'),
    (74.685, 'wrath_axe'), (75.007, 'wrath_axe+'), (75.732, 'spiral_blow'), (76.385, 'wrath_axe+'),
    (76.857, 'wrath_axe+'), (77.5, 'crimson_blow'), (78.084, 'twin_rush'), (78.897, 'axe_spiral'),
    (81.202, 'crimson_blow'), (81.765, 'spiral_blow'), (83.223, 'wrath_axe'), (83.554, 'wrath_axe+'),
    (84.189, 'twin_rush'), (84.834, 'wrath_axe+'), (85.315, 'crimson_blow'), (86.039, 'wrath_axe+'),
    (86.842, 'crimson_blow'), (87.823, 'muku_scout', 'imagine'), (88.509, 'blackland_fox', 'imagine'),
    (89.093, 'axe_spiral'), (91.93, 'spiral_blow'), (92.433, 'wrath_axe'), (92.835, 'twin_rush'),
    (93.308, 'wrath_axe+'), (94.153, 'burning_gear', 'end'), (94.523, 'wrath_axe+'), (94.996, 'crimson_blow'),
    (95.64, 'wrath_axe+'), (96.202, 'twin_rush'), (96.865, 'crimson_blow'), (97.901, 'axe_spiral'),
    (100.132, 'spiral_blow'), (100.623, 'wrath_axe'), (100.965, 'twin_rush'), (101.357, 'wrath_axe+'),
    (102.091, 'crimson_blow'), (102.825, 'wrath_axe+'), (103.387, 'crimson_blow'), (104.041, 'wrath_axe+'),
    (104.684, 'crimson_blow'), (105.398, 'crimson_blow'), (105.96, 'twin_rush'), (106.533, 'spiral_blow'),
    (107.347, 'axe_spiral'), (109.41, 'spiral_blow'), (109.892, 'twin_rush'), (110.304, 'wrath_axe'),
    (110.716, 'crimson_blow'), (111.289, 'wrath_axe+'), (112.094, 'crimson_blow'), (112.835, 'wrath_axe+'),
    (113.29, 'spiral_blow'), (113.853, 'wrath_axe+'), (114.485, 'crimson_blow'), (115.22, 'axe_spiral'),
    (117.645, 'crimson_blow'), (118.285, 'twin_rush'), (118.855, 'spiral_blow'), (119.502, 'crimson_blow'),
    (120.303, 'burning_gear', 'end'), (120.388, 'wrath_axe'), (120.709, 'wrath_axe+'), (121.524, 'wrath_axe+'),
    (122.077, 'crimson_blow'), (122.721, 'wrath_axe+'), (123.374, 'spiral_blow'), (124.099, 'axe_spiral'),
    (126.322, 'twin_rush'), (126.804, 'crimson_blow'), (127.358, 'twin_rush'), (128.001, 'crimson_blow'),
    (128.576, 'wrath_axe'), (128.968, 'spiral_blow'), (129.471, 'wrath_axe+'), (130.186, 'crimson_blow'),
    (130.909, 'wrath_axe+'), (131.483, 'crimson_blow'), (132.127, 'wrath_axe+'), (132.861, 'axe_spiral'),
    (135.021, 'twin_rush'), (135.514, 'crimson_blow'), (136.4, 'crimson_blow'), (137.053, 'spiral_blow'),
    (138.009, 'twin_rush'), (138.421, 'wrath_axe'), (138.752, 'wrath_axe+'), (139.556, 'wrath_axe+'),
    (139.958, 'spiral_blow'), (140.622, 'wrath_axe+'), (141.427, 'axe_spiral'), (143.769, 'crimson_blow'),
    (144.413, 'twin_rush'), (145.126, 'crimson_blow'), (145.87, 'spiral_blow'), (147.389, 'wrath_axe'),
    (147.711, 'wrath_axe+'), (148.604, 'burning_gear', 'end'), (148.997, 'wrath_axe+'), (149.48, 'wrath_axe+'),
    (150.053, 'twin_rush'), (150.535, 'crimson_blow'), (151.339, 'axe_spiral'), (153.702, 'crimson_blow'),
    (154.739, 'spiral_blow'), (155.875, 'wrath_axe'), (156.196, 'wrath_axe+'), (157.0, 'wrath_axe+'),
    (157.403, 'twin_rush'), (157.904, 'wrath_axe+'), (158.538, 'crimson_blow'), (159.261, 'crimson_blow'),
    (159.915, 'spiral_blow'), (160.649, 'axe_spiral'), (163.041, 'twin_rush'), (163.525, 'spiral_blow'),
    (164.339, 'crimson_blow'), (164.832, 'wrath_axe'), (165.405, 'crimson_blow'), (165.878, 'wrath_axe+'),
    (166.612, 'spiral_blow'), (167.255, 'wrath_axe+'), (167.978, 'wrath_axe+'), (168.834, 'muku_scout', 'imagine'),
    (169.544, 'blackland_fox', 'imagine'), (170.151, 'axe_spiral'), (172.515, 'crimson_blow'), (173.169, 'twin_rush'),
    (173.893, 'crimson_blow'), (174.457, 'wrath_axe'), (174.859, 'twin_rush'), (175.271, 'wrath_axe+'),
    (176.094, 'crimson_blow'), (176.899, 'wrath_axe+'), (177.503, 'burning_gear', 'end'), (177.793, 'wrath_axe+'),
    (178.346, 'twin_rush'), (178.99, 'axe_spiral'),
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
    id="s4_twin_striker_formless_320_sixth_x3",
    display_name="Twin Striker (Formless, S4・極320 金・第六感X3・3分間の実測の押し方)",
    build=build_character,
    rotation=rotation,
    setup=setup,
    duration=180,
    target=MEASURED_TARGET,
)
