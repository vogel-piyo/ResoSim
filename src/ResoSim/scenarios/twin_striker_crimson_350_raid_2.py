"""S4 の炎舞・レイド武器350＋S4 のレイド装備2部位・3分間の実測（2026-12-28）の2本目を、実測で押した順と時刻のまま回すもの。

ビルド・対象・開始状態・時刻の決め方は1本目（`twin_striker_crimson_350_raid.py`）と同じで、押した時刻とバーニングチャージの
発動したアクスだけが違う。1本目よりアクスとクロスの間隔が短く、クロスラッシュの付いている時間が長い。
"""

from scenarios.twin_striker_crimson_350_raid import replay_scenario

# バーニングチャージが発動したブレイズアクス（何回目のアクスか。1始まり）→ 付いた数
BURNING_CHARGE_AXES = {5: 1, 9: 1, 13: 1, 19: 1, 21: 1, 23: 1, 27: 1}

# (実測の目印の時刻, スキル[, 目印の種類＝hit/end/imagine/cancel。省略は hit])
PRESSES = (
    (-1.41, "burning_gear", "end"), (-0.937, "heaven_sky", "imagine"), (-0.236, "igoleus", "imagine"),
    (0.23, "ignition", "end"), (0.494, "blaze_axe"), (1.128, "burning_cross"), (1.303, "blazing_swing"),
    (1.403, "burning_rush"), (4.528, "blaze_axe"), (5.173, "burning_cross"), (5.263, "burning_rush"),
    (8.603, "blaze_axe"), (8.81, "blazing_swing", "cancel"), (9.166, "burning_cross"), (9.256, "burning_rush"),
    (16.312, "blaze_axe"), (16.945, "burning_cross"), (17.106, "burning_rush"), (25.496, "blaze_axe"),
    (25.76, "blazing_swing", "cancel"), (26.253, "burning_cross"), (26.332, "burning_rush"),
    (30.34, "burning_gear", "end"), (30.821, "igoleus", "imagine"), (31.301, "blaze_axe"),
    (32.02, "ignition", "end"), (31.784, "blazing_swing"), (32.527, "burning_cross"), (32.698, "burning_rush"),
    (35.906, "blaze_axe"), (36.563, "burning_cross"), (36.641, "burning_rush"), (43.097, "blaze_axe"),
    (43.751, "burning_cross"), (43.923, "burning_rush"), (52.066, "blaze_axe"),
    (52.34, "blazing_swing", "cancel"), (52.891, "burning_cross"), (52.992, "burning_rush"),
    (57.196, "blaze_axe"), (57.849, "burning_cross"), (58.029, "burning_rush"), (60.99, "ignition", "end"),
    (61.429, "blaze_axe"), (61.933, "blazing_swing"), (62.345, "burning_cross"),
    (62.481, "blazing_swing", "cancel"), (62.676, "burning_rush"), (65.03, "burning_gear", "end"),
    (65.372, "blaze_axe"), (65.703, "burning_rush"), (70.605, "blaze_axe"), (71.262, "burning_cross"),
    (71.339, "burning_rush"), (75.159, "blaze_axe"), (75.741, "burning_cross"), (76.143, "blazing_swing"),
    (76.224, "blazing_swing"), (76.394, "burning_rush"), (79.191, "heaven_sky", "imagine"),
    (79.871, "igoleus", "imagine"), (80.328, "blaze_axe"), (80.57, "blazing_swing", "cancel"),
    (81.072, "burning_cross"), (81.152, "burning_rush"), (87.527, "blaze_axe"), (87.929, "blazing_swing"),
    (88.191, "blazing_swing"), (88.271, "blazing_swing"), (88.361, "burning_rush"), (90.79, "ignition", "end"),
    (91.177, "blaze_axe"), (91.74, "burning_cross"), (91.91, "burning_rush"), (96.791, "burning_gear", "end"),
    (97.2, "blaze_axe"), (97.832, "burning_cross"), (97.853, "burning_rush"), (104.608, "blaze_axe"),
    (105.253, "burning_cross"), (105.342, "burning_rush"), (109.365, "blaze_axe"), (110.017, "burning_cross"),
    (110.179, "burning_rush"), (113.797, "blaze_axe"), (114.441, "burning_cross"), (114.611, "burning_rush"),
    (118.523, "blaze_axe"), (119.187, "burning_cross"), (119.357, "burning_rush"), (121.14, "ignition", "end"),
    (121.59, "blaze_axe"), (122.233, "burning_cross"), (122.394, "burning_rush"), (128.142, "blaze_axe"),
    (129.038, "burning_cross"), (129.138, "burning_rush"), (130.51, "burning_gear", "end"),
    (130.837, "blaze_axe"), (131.1, "blazing_swing", "cancel"), (131.241, "burning_rush"),
    (133.36, "blaze_axe"), (134.003, "burning_cross"), (134.173, "burning_rush"), (141.245, "blaze_axe"),
    (141.919, "burning_cross"), (141.999, "burning_rush"), (145.693, "blaze_axe"), (146.429, "burning_cross"),
    (146.519, "burning_rush"), (150.75, "ignition", "end"), (151.136, "blaze_axe"),
    (151.48, "blazing_swing", "cancel"), (151.96, "burning_cross"), (152.04, "burning_rush"),
    (159.271, "heaven_sky", "imagine"), (159.961, "igoleus", "imagine"), (160.449, "blaze_axe"),
    (161.083, "burning_cross"), (161.254, "burning_rush"), (163.88, "burning_gear", "end"),
    (164.173, "blaze_axe"), (164.506, "blazing_swing"), (164.587, "burning_rush"), (168.257, "blaze_axe"),
    (168.52, "blazing_swing", "cancel"), (168.86, "burning_cross"), (169.041, "burning_rush"),
    (176.171, "blaze_axe"), (176.25, "blazing_swing", "cancel"), (176.673, "burning_cross"),
    (176.833, "burning_rush"),
)

SCENARIO = replay_scenario(
    "s4_twin_striker_crimson_350_raid_2",
    "Twin Striker (Crimson, S4・レイド武器350・3分間の実測の押し方・2本目)",
    PRESSES, BURNING_CHARGE_AXES,
)
