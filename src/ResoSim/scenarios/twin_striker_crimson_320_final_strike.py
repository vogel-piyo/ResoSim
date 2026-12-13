"""S4 の炎舞・極320（金）・炎舞一閃（最後の一撃）と夢幻アローレインの3分間の実測を、押した順と時刻のまま回すもの。

ビルドは測定時のビルド（`measured_builds/s4_crimson_3min_320_final_strike.json`。GUI のビルドの `spec` の形。ローテーションは実測と違う）:
炎舞一閃・心相晶夢幻アローレイン Lv64（会心の矢・力溜め連射など）・第六感X7/X4・クラス防御X2・特異点X4・マスタリースキルは
バーニングギア・イマジンはイゴレウス＋ヘヴンスカイ・料理と薬なし。開始は炎舞ゲージ0・霊火100（上限150）。

**対象は測定用のかかし1体**（満タンから始まり、最初の約1.6秒で10%の無敵のラインまで減る——HP の減りの合計 1,597,530＝90%）。
イゴレウスの範囲攻撃が当たっている近くのかかし2体の分（1.28M）は計算に入らない。

イグニッション・ヘヴンスカイ・イゴレウスは最初のヒットより前に押している。この測定はバフとダメージの記録の時刻がそろっている
（アクスのHP吸収のバフは26回とも命中と同じ時刻）。

ローテーションは実測で押した順と時刻（`PRESSES`。書き方と押す時刻の決め方は `twin_striker_crimson_320_gold.py`）。
最後の一撃は派生の状態によらず、実測で溜まっていた会心の数（`FINAL_STRIKE_CRITS`。直前の1回のラッシュの会心）で押す。
バーニングチャージは実測と同じアクスで発動させる（`BURNING_CHARGE_AXES`）。
"""

from pathlib import Path

from engine.actions import Call, SkillAction, WaitUntil
from engine.rotation.rotation import Rotation
from scenarios import twin_striker_crimson_320_gold as gold
from scenarios.rotation_script import usable
from scenarios.scenario import Scenario
from scenarios.targets import MEASURED_TARGET

BUILD_JSON = (
    Path(__file__).resolve().parent / "measured_builds" / "s4_crimson_3min_320_final_strike.json"
)

# バーニングチャージが発動したブレイズアクス（何回目のアクスか。1始まり）→ 付いた数
BURNING_CHARGE_AXES = {8: 1, 17: 1, 20: 1}

# 最後の一撃を押した時点の、直前の1回のラッシュの会心の数
FINAL_STRIKE_CRITS = (20, 18, 20, 24, 14, 31, 19, 12, 11, 16, 32, 34, 13, 6, 14, 21, 3, 10, 29, 31)

# イグニッションの発動の終わり（最初の手の目印）の時刻
FIRST_PRESS_END = -1.538

# (実測の目印の時刻, スキル[, 目印の種類＝hit/end/imagine。省略は hit])
PRESSES = (
    (-1.538, "ignition", "end"), (-0.975, "heaven_sky", "imagine"), (-0.332, "igoleus", "imagine"),
    (0.251, "blaze_axe"), (1.005, "burning_cross"), (1.336, "burning_gear", "end"), (1.507, "burning_rush"),
    (5.83, "final_strike"), (6.333, "blaze_axe"), (7.068, "burning_cross"), (7.148, "burning_rush"),
    (11.531, "final_strike"), (11.954, "blaze_axe"), (12.638, "burning_cross"), (12.718, "burning_rush"),
    (16.975, "blaze_axe"), (17.615, "burning_cross"), (18.028, "final_strike"), (18.28, "burning_rush"),
    (28.997, "ignition", "end"), (29.5, "igoleus", "imagine"), (30.064, "blaze_axe"), (30.939, "burning_cross"),
    (31.352, "final_strike"), (31.674, "burning_rush"), (35.325, "blaze_axe"), (35.965, "final_strike"),
    (36.526, "burning_gear", "end"), (37.008, "burning_cross"), (37.178, "burning_rush"), (44.155, "final_strike"),
    (44.677, "blaze_axe"), (45.44, "burning_cross"), (45.52, "burning_rush"), (52.135, "final_strike"),
    (52.706, "blaze_axe"), (53.461, "burning_cross"), (53.631, "burning_rush"), (61.075, "ignition", "end"),
    (61.488, "blaze_axe"), (62.241, "burning_cross"), (62.753, "final_strike"), (63.014, "burning_rush"),
    (67.992, "final_strike"), (68.575, "blaze_axe"), (69.319, "burning_cross"), (69.49, "burning_rush"),
    (71.742, "burning_gear", "end"), (72.073, "blaze_axe"), (73.24, "burning_cross"), (73.442, "burning_rush"),
    (79.82, "final_strike"), (80.475, "heaven_sky", "imagine"), (81.128, "igoleus", "imagine"),
    (81.711, "blaze_axe"), (82.294, "burning_cross"), (82.456, "burning_rush"), (92.118, "ignition", "end"),
    (92.611, "final_strike"), (93.104, "blaze_axe"), (93.777, "burning_cross"), (93.948, "burning_rush"),
    (101.021, "final_strike"), (101.583, "blaze_axe"), (102.378, "burning_cross"), (102.469, "burning_rush"),
    (105.102, "burning_gear", "end"), (105.503, "blaze_axe"), (105.896, "burning_rush"), (111.76, "final_strike"),
    (112.344, "blaze_axe"), (113.066, "burning_cross"), (113.147, "burning_rush"), (118.431, "blaze_axe"),
    (119.186, "burning_cross"), (119.284, "burning_rush"), (122.764, "final_strike"), (123.176, "ignition", "end"),
    (123.607, "blaze_axe"), (124.662, "burning_cross"), (124.662, "burning_rush"), (130.504, "final_strike"),
    (131.018, "blaze_axe"), (131.833, "burning_cross"), (132.014, "burning_rush"), (139.318, "final_strike"),
    (139.811, "burning_gear", "end"), (140.133, "blaze_axe"), (140.876, "burning_cross"), (141.078, "burning_rush"),
    (146.309, "blaze_axe"), (147.184, "burning_rush"), (149.476, "final_strike"), (149.969, "blaze_axe"),
    (150.783, "burning_cross"), (150.883, "burning_rush"), (156.873, "ignition", "end"),
    (157.432, "igoleus", "imagine"), (158.005, "blaze_axe"), (158.73, "burning_cross"), (159.232, "final_strike"),
    (159.544, "burning_rush"), (161.001, "heaven_sky", "imagine"), (161.475, "blaze_axe"),
    (162.299, "burning_cross"), (162.39, "burning_rush"), (168.664, "final_strike"), (169.147, "blaze_axe"),
    (169.791, "burning_cross"), (169.983, "burning_rush"), (175.464, "burning_gear", "end"), (175.705, "blaze_axe"),
    (176.278, "final_strike"), (176.561, "burning_rush"),
)


def _spec():
    import json
    from webapp.builds import spec_from_json
    with open(BUILD_JSON, encoding="utf-8") as handle:
        return spec_from_json(json.load(handle))


def build_character():
    from dataclasses import replace
    from game_data.abilities.twin_striker_crimson import BurningCharge
    from optimizer.spec import build_character as build

    character = build(_spec())
    return replace(character, abilities=tuple(
        gold.replay_burning_charge(BURNING_CHARGE_AXES) if type(ability) is BurningCharge else ability
        for ability in character.abilities if ability.name != "crimson_flame_flash"
    ))


def setup(simulator):
    from optimizer.battle import setup as battle_setup
    from optimizer.spec import template
    spec = _spec()
    battle_setup(spec, template(spec.template))(simulator)


def _lead_time(simulator, name, anchor):
    if name != "final_strike":
        return gold.lead_time(simulator, name, anchor)
    from game_data.skills.twin_striker_crimson import FinalStrike
    skill = FinalStrike()
    return skill.attacks[0].at * simulator.timing.for_skill(simulator, skill).activation_time


def rotation():
    origin = {}     # 計算の時刻 − 実測の時刻（最初の手を0秒に押す）

    def measured_now(simulator):
        if not origin:
            origin["offset"] = gold.lead_time(simulator, "ignition", "end") - FIRST_PRESS_END
        return simulator.state.time - origin["offset"]

    def due(when, skill, anchor):
        return lambda sim: measured_now(sim) >= when - _lead_time(sim, skill, anchor) - 1e-9 and gold.idle(sim)

    def final_strike(crits):
        from game_data.abilities.twin_striker_crimson import fire_final_strike
        return Call(lambda sim: fire_final_strike(sim, crits))

    actions = []
    crits = iter(FINAL_STRIKE_CRITS)
    for when, skill, *anchor in PRESSES:
        actions.append(WaitUntil(due(when, skill, *(anchor or ["hit"])), poll=0.01))
        if skill == "final_strike":
            actions.append(final_strike(next(crits)))
            continue
        actions.append(WaitUntil(usable(skill), poll=0.01, timeout=gold.PRESS_WAIT_LIMIT))
        actions.append(SkillAction(skill))
    return Rotation(actions)


SCENARIO = Scenario(
    id="s4_twin_striker_crimson_320_final_strike",
    display_name="Twin Striker (Crimson, S4・極320 金・最後の一撃と夢幻アローレインの3分間の実測の押し方)",
    build=build_character,
    rotation=rotation,
    setup=setup,
    duration=180,
    target=MEASURED_TARGET,
)
