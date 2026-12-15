"""S4 の双炎型・極320（金）・3分間の実測（2026-12-15。特異点X2・心相晶 Lv65）を、実測で押した順と時刻のまま回すもの。

ビルドは特異点X1 の測定（`twin_striker_formless_320_x1`）の特異点X1 を**特異点X2（G2）に戻した**もの
（`measured_builds/s4_formless_3min_320_x2_lv65.json`）。1つめの測定（`twin_striker_formless_320`）との違いは心相晶のレベル（65。1つめは 64）だけ。
通常攻撃（ブレイズスイング）も押している。

対象・押し方は1つめの測定と同じ形（`twin_striker_formless_320` の docstring）。**この測定はバフの付いた時刻の記録がダメージより0.06秒早い**
（`BUFF_LOG_OFFSET`。ムークスカウト・バーニングギア・ブラックランドフォックスのバフで、付いた時刻に0.01〜0.10秒を足すと消えた時刻までちょうど効果時間）。

`PRESSES` は ZDPS の CSV（`Encounter_46_*`）から、特異点X1 の測定と同じ規則で作った
（同じ規則で特異点X1 の測定から作ると、その `PRESSES` と手・目印が同じになる）。クリムゾンブロウへの派生は計算の規則のままで、
Soaring Flame がすべて計算と0.5秒以内で合う。測定の前の獲得の数は0で合う。

この測定でクリムゾンブロウの派生の消え方が分かった: 1段目の後（2段目を押せる4秒の間）に起きた派生は、2段目を押さずに
4秒が過ぎると一緒に消える（72.9秒・171.1秒。`skills/twin_striker_formless.arm_crimson_blow`）。
"""

from scenarios import twin_striker_formless_320 as first
from scenarios.scenario import Scenario
from scenarios.targets import MEASURED_TARGET

BUILD_JSON = first.BUILD_JSON.with_name("s4_formless_3min_320_x2_lv65.json")

# バフの記録がダメージの記録より早い秒数
BUFF_LOG_OFFSET = 0.06

# (実測の目印の時刻, スキル[, 目印の種類＝hit/end/imagine/use。省略は hit])。end/imagine/use の時刻は BUFF_LOG_OFFSET を足したもの
PRESSES = (
    (0.0, 'spiral_blow'), (0.443, 'axe_spiral', 'use'), (0.825, 'twin_rush'), (2.414, 'axe_spiral'),
    (3.438, 'spiral_blow'), (4.163, 'blazing_swing'), (4.324, 'blazing_swing'), (4.967, 'axe_spiral'),
    (5.531, 'wrath_axe'), (6.094, 'wrath_axe+'), (6.979, 'wrath_axe+'), (7.461, 'wrath_axe+'),
    (8.272, 'burning_gear', 'end'), (8.754, 'muku_scout', 'imagine'), (9.462, 'blackland_fox', 'imagine'),
    (10.036, 'axe_spiral'), (12.116, 'crimson_blow'), (12.941, 'crimson_blow'), (13.655, 'spiral_blow'),
    (13.977, 'wrath_axe'), (14.299, 'wrath_axe+'), (15.113, 'wrath_axe+'), (15.583, 'wrath_axe+'), (16.14, 'twin_rush'),
    (16.713, 'spiral_blow'), (17.196, 'twin_rush'), (17.76, 'crimson_blow'), (18.494, 'crimson_blow'),
    (19.208, 'blazing_swing'), (19.379, 'blazing_swing'), (19.862, 'blazing_swing'), (20.263, 'spiral_blow'),
    (21.48, 'wrath_axe'), (22.063, 'axe_spiral'), (22.797, 'wrath_axe+'), (23.521, 'wrath_axe+'),
    (24.004, 'wrath_axe+'), (24.81, 'axe_spiral'), (26.803, 'crimson_blow'), (27.366, 'twin_rush'),
    (28.011, 'crimson_blow'), (28.574, 'twin_rush'), (29.138, 'spiral_blow'), (29.712, 'wrath_axe'),
    (30.043, 'wrath_axe+'), (30.93, 'wrath_axe+'), (31.412, 'wrath_axe+'), (32.306, 'crimson_blow'),
    (33.132, 'axe_spiral'), (35.625, 'crimson_blow'), (36.269, 'twin_rush'), (36.833, 'spiral_blow'),
    (38.553, 'burning_gear', 'end'), (38.996, 'axe_spiral'), (39.99, 'wrath_axe'), (40.323, 'wrath_axe+'),
    (41.116, 'wrath_axe+'), (41.619, 'wrath_axe+'), (42.192, 'twin_rush'), (42.673, 'crimson_blow'),
    (43.551, 'crimson_blow'), (44.113, 'spiral_blow'), (44.677, 'blazing_swing'), (44.848, 'blazing_swing'),
    (45.422, 'blazing_swing'), (46.387, 'blazing_swing'), (47.031, 'axe_spiral'), (49.273, 'spiral_blow'),
    (49.836, 'twin_rush'), (50.4, 'crimson_blow'), (51.194, 'crimson_blow'), (51.678, 'wrath_axe'),
    (52.009, 'wrath_axe+'), (52.812, 'wrath_axe+'), (53.285, 'wrath_axe+'), (53.848, 'twin_rush'),
    (54.33, 'spiral_blow'), (55.135, 'blazing_swing'), (55.306, 'blazing_swing'), (56.292, 'axe_spiral'),
    (58.426, 'crimson_blow'), (59.159, 'crimson_blow'), (59.652, 'wrath_axe'), (60.125, 'wrath_axe+'),
    (60.85, 'wrath_axe+'), (61.423, 'wrath_axe+'), (62.067, 'spiral_blow'), (62.71, 'twin_rush'),
    (65.517, 'axe_spiral'), (67.959, 'spiral_blow'), (68.523, 'twin_rush'), (69.157, 'crimson_blow'),
    (69.65, 'wrath_axe'), (70.073, 'wrath_axe+'), (70.947, 'wrath_axe+'), (71.532, 'burning_gear', 'end'),
    (71.783, 'wrath_axe+'), (72.568, 'axe_spiral'), (74.308, 'twin_rush'), (74.792, 'spiral_blow'),
    (77.537, 'spiral_blow'), (78.745, 'twin_rush'), (79.228, 'wrath_axe'), (79.57, 'wrath_axe+'),
    (80.364, 'wrath_axe+'), (80.848, 'wrath_axe+'), (81.582, 'axe_spiral'), (83.713, 'spiral_blow'),
    (84.286, 'crimson_blow'), (85.091, 'crimson_blow'), (85.653, 'twin_rush'), (86.528, 'spiral_blow'),
    (87.806, 'wrath_axe'), (88.128, 'wrath_axe+'), (88.924, 'wrath_axe+'), (89.413, 'wrath_axe+'),
    (90.432, 'muku_scout', 'imagine'), (91.134, 'blackland_fox', 'imagine'), (91.649, 'axe_spiral'),
    (94.114, 'spiral_blow'), (94.677, 'twin_rush'), (95.34, 'crimson_blow'), (96.145, 'crimson_blow'),
    (96.8, 'twin_rush'), (97.364, 'spiral_blow'), (97.927, 'wrath_axe'), (98.248, 'wrath_axe+'), (99.134, 'wrath_axe+'),
    (99.617, 'wrath_axe+'), (100.581, 'axe_spiral'), (103.352, 'burning_gear', 'end'), (103.659, 'crimson_blow'),
    (104.222, 'twin_rush'), (104.875, 'crimson_blow'), (105.842, 'spiral_blow'), (106.475, 'twin_rush'),
    (106.967, 'wrath_axe'), (107.29, 'wrath_axe+'), (108.084, 'wrath_axe+'), (108.497, 'wrath_axe+'),
    (109.141, 'spiral_blow'), (109.694, 'crimson_blow'), (110.509, 'crimson_blow'), (111.646, 'twin_rush'),
    (112.222, 'spiral_blow'), (112.87, 'axe_spiral'), (115.335, 'spiral_blow'), (116.312, 'wrath_axe'),
    (116.624, 'wrath_axe+'), (117.428, 'wrath_axe+'), (117.921, 'wrath_axe+'), (118.485, 'twin_rush'),
    (119.049, 'crimson_blow'), (119.774, 'crimson_blow'), (120.425, 'spiral_blow'), (122.116, 'axe_spiral'),
    (124.177, 'spiral_blow'), (124.82, 'twin_rush'), (125.222, 'wrath_axe'), (125.615, 'wrath_axe+'),
    (126.419, 'wrath_axe+'), (127.003, 'wrath_axe+'), (127.648, 'spiral_blow'), (128.301, 'crimson_blow'),
    (129.186, 'crimson_blow'), (129.99, 'twin_rush'), (131.288, 'axe_spiral'), (133.642, 'spiral_blow'),
    (134.93, 'axe_spiral'), (135.734, 'burning_gear', 'end'), (135.976, 'wrath_axe'), (136.317, 'wrath_axe+'),
    (137.061, 'wrath_axe+'), (137.534, 'wrath_axe+'), (138.096, 'twin_rush'), (138.669, 'crimson_blow'),
    (139.383, 'crimson_blow'), (140.027, 'spiral_blow'), (141.867, 'axe_spiral'), (143.999, 'twin_rush'),
    (144.552, 'spiral_blow'), (144.982, 'wrath_axe'), (145.286, 'wrath_axe+'), (146.091, 'wrath_axe+'),
    (146.563, 'wrath_axe+'), (147.217, 'crimson_blow'), (147.942, 'crimson_blow'), (148.737, 'spiral_blow'),
    (149.32, 'twin_rush'), (150.195, 'axe_spiral'), (152.429, 'spiral_blow'), (154.269, 'twin_rush'),
    (154.681, 'wrath_axe'), (154.933, 'wrath_axe+'), (155.738, 'wrath_axe+'), (156.231, 'wrath_axe+'),
    (156.888, 'crimson_blow'), (157.678, 'crimson_blow'), (158.41, 'spiral_blow'), (159.203, 'axe_spiral'),
    (161.55, 'twin_rush'), (162.103, 'spiral_blow'), (163.632, 'wrath_axe'), (164.055, 'wrath_axe+'),
    (164.858, 'wrath_axe+'), (165.422, 'spiral_blow'), (166.055, 'wrath_axe+'), (166.709, 'twin_rush'),
    (167.262, 'crimson_blow'), (168.273, 'burning_gear', 'end'), (168.631, 'axe_spiral'),
    (171.064, 'muku_scout', 'imagine'), (171.774, 'blackland_fox', 'imagine'), (172.212, 'spiral_blow'),
    (172.765, 'twin_rush'), (173.248, 'crimson_blow'), (173.822, 'wrath_axe'), (174.072, 'wrath_axe+'),
    (174.921, 'wrath_axe+'), (175.378, 'wrath_axe+'), (176.112, 'crimson_blow'), (176.767, 'spiral_blow'),
    (177.25, 'twin_rush'), (178.206, 'axe_spiral'),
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
    id="s4_twin_striker_formless_320_x2_lv65",
    display_name="Twin Striker (Formless, S4・極320 金・特異点X2 Lv65・3分間の実測の押し方)",
    build=build_character,
    rotation=rotation,
    setup=setup,
    duration=180,
    target=MEASURED_TARGET,
)
