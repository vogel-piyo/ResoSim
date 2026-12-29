"""S4 の炎舞・レイド武器350＋S4 のレイド装備2部位・3分間の実測（2026-12-28）の1本目を、実測で押した順と時刻のまま回すもの。

同じビルドの2本目は `twin_striker_crimson_350_raid_2.py`（ビルドと回し方はここのものを使う）。

ビルドは測定時のビルド（`measured_builds/s4_crimson_3min_350_raid.json`。GUI のビルドの `spec` の形。ローテーションは実測と違う）。
S4炎舞3分320金幻夢2（`twin_striker_crimson_320_gold_genmu.py`）とのおもな違い:

- 武器がレイド武器350（会心ダメージ）、腕・腕輪左がレイド装備350（`s4_raid` の2部位。ラッシュとフレイムスピンの防御力無視+30%）、
  ほかは極340（脚・腕輪右だけ極320）
- 因子が G3・映痕20個・心相晶ステータスハーモニー Lv74・精錬 Lv30（腕輪右だけ27）
- 開始状態はすべてのリソースが100%（テンプレートのまま。実測も最初のヒットで熱き戦意に入っている）

**対象は測定用のかかし1体**（満タンから始まる）。イゴレウスの範囲攻撃が当たっている近くのかかしの分（1本目 4.00M・2本目 2.92M）は計算に入らない。

**この測定はバフの付いた時刻の記録がダメージの記録より0.61秒早い**（`BUFF_LOG_OFFSET`。アクスのHP吸収のバフは2本の59回とも命中の
0.56〜0.70秒前。消えた時刻はずれていない）。

ローテーションは実測で押した順と時刻（`PRESSES`。書き方と押す時刻の決め方は `twin_striker_crimson_320_gold.py`。バフから読む時刻は
`BUFF_LOG_OFFSET` を足したもの）。通常攻撃のスタックのうち、前のスタックからちょうど約5秒後に付いたものは余韻残響で戻ったものなので押していない。
バーニングチャージは実測と同じアクスで発動させる（`BURNING_CHARGE_AXES`）。
"""

from pathlib import Path

from engine.actions import SkillAction, WaitUntil
from engine.rotation.rotation import Rotation
from scenarios import twin_striker_crimson_320_gold as gold
from scenarios.rotation_script import usable
from scenarios.scenario import Scenario
from scenarios.targets import MEASURED_TARGET

BUILD_JSON = Path(__file__).resolve().parent / "measured_builds" / "s4_crimson_3min_350_raid.json"

# バフの記録がダメージの記録より早い秒数
BUFF_LOG_OFFSET = 0.61

# バーニングチャージが発動したブレイズアクス（何回目のアクスか。1始まり）→ 付いた数
BURNING_CHARGE_AXES = {2: 1, 8: 1, 12: 1, 17: 1, 21: 1, 24: 1}

# (実測の目印の時刻, スキル[, 目印の種類＝hit/end/imagine/cancel。省略は hit])
PRESSES = (
    (-1.335, "burning_gear", "end"), (-0.864, "heaven_sky", "imagine"), (-0.174, "igoleus", "imagine"),
    (0.29, "ignition", "end"), (0.635, "blaze_axe"), (1.37, "burning_cross"),
    (1.385, "blazing_swing", "cancel"), (1.924, "burning_cross"), (2.005, "burning_rush"), (8.586, "blaze_axe"),
    (9.16, "burning_cross"), (9.326, "blazing_swing", "cancel"), (9.83, "burning_cross"),
    (9.924, "burning_rush"), (17.095, "blaze_axe"), (17.69, "burning_cross"), (17.849, "burning_rush"),
    (30.515, "burning_gear", "end"), (31.066, "igoleus", "imagine"), (31.571, "blaze_axe"),
    (31.815, "blazing_swing", "cancel"), (32.64, "ignition", "end"), (32.316, "burning_cross"),
    (32.798, "burning_rush"), (35.755, "blaze_axe"), (36.319, "burning_cross"), (36.51, "burning_rush"),
    (43.482, "blaze_axe"), (43.725, "blazing_swing", "cancel"), (44.217, "burning_cross"),
    (44.378, "burning_rush"), (51.029, "blaze_axe"), (51.421, "blazing_swing"), (51.754, "burning_rush"),
    (54.237, "blaze_axe"), (54.951, "burning_cross"), (55.105, "blazing_swing", "cancel"),
    (55.685, "burning_cross"), (55.766, "burning_rush"), (63.02, "ignition", "end"), (63.419, "blaze_axe"),
    (63.785, "blazing_swing"), (64.306, "burning_gear", "end"), (64.822, "burning_cross"),
    (64.903, "burning_rush"), (72.219, "blaze_axe"), (72.872, "burning_cross"), (72.963, "burning_rush"),
    (79.306, "heaven_sky", "imagine"), (79.986, "igoleus", "imagine"), (80.475, "blaze_axe"),
    (80.735, "blazing_swing", "cancel"), (81.29, "burning_cross"), (81.371, "burning_rush"),
    (93.1, "ignition", "end"), (93.146, "blazing_swing", "cancel"), (93.51, "blaze_axe"),
    (94.094, "burning_cross"), (94.658, "burning_cross"), (94.819, "burning_rush"),
    (96.486, "burning_gear", "end"), (96.813, "blaze_axe"), (97.154, "burning_rush"), (102.1, "blaze_axe"),
    (102.753, "burning_cross"), (102.924, "burning_rush"), (110.329, "blaze_axe"), (110.914, "burning_cross"),
    (111.085, "burning_rush"), (123.17, "ignition", "end"), (123.524, "blaze_axe"),
    (123.875, "blazing_swing", "cancel"), (124.419, "burning_cross"), (124.51, "burning_rush"),
    (130.085, "burning_gear", "end"), (130.416, "blaze_axe"), (130.735, "blazing_swing", "cancel"),
    (131.139, "burning_cross"), (131.321, "burning_rush"), (135.202, "blaze_axe"), (135.856, "burning_cross"),
    (135.947, "burning_rush"), (139.177, "blaze_axe"), (139.911, "burning_cross"), (140.011, "burning_rush"),
    (151.07, "blaze_axe"), (151.804, "burning_cross"), (151.894, "burning_rush"), (153.71, "ignition", "end"),
    (154.127, "blaze_axe"), (154.459, "burning_rush"), (158.171, "blaze_axe"), (158.985, "burning_cross"),
    (159.145, "burning_rush"), (160.347, "heaven_sky", "imagine"), (161.027, "igoleus", "imagine"),
    (161.571, "blaze_axe"), (161.805, "blazing_swing", "cancel"), (162.214, "burning_cross"),
    (162.395, "burning_rush"), (163.755, "burning_gear", "end"), (164.036, "blaze_axe"),
    (164.438, "burning_rush"), (165.081, "burning_cross"), (165.6, "burning_rush"), (167.233, "blaze_axe"),
    (167.465, "blazing_swing", "cancel"), (167.878, "burning_cross"), (167.958, "burning_rush"),
    (175.093, "blaze_axe"), (175.427, "blazing_swing"), (175.898, "burning_cross"), (175.988, "burning_rush"),
)


def _spec():
    import json
    from webapp.builds import spec_from_json
    with open(BUILD_JSON, encoding="utf-8") as handle:
        return spec_from_json(json.load(handle))


def build_character(charge_axes):
    from dataclasses import replace
    from game_data.abilities.twin_striker_crimson import BurningCharge
    from optimizer.spec import build_character as build

    character = build(_spec())
    return replace(character, abilities=tuple(
        gold.replay_burning_charge(charge_axes) if type(ability) is BurningCharge else ability
        for ability in character.abilities
    ))


def setup(simulator):
    from optimizer.battle import setup as battle_setup
    from optimizer.spec import template
    spec = _spec()
    apply = battle_setup(spec, template(spec.template))
    if apply is not None:
        apply(simulator)


def rotation(presses):
    origin = {}     # 計算の時刻 − 実測の時刻（最初の手を0秒に押す）

    def measured_now(simulator):
        if not origin:
            when, skill, anchor = presses[0]
            origin["offset"] = gold.lead_time(simulator, skill, anchor) - when
        return simulator.state.time - origin["offset"]

    def due(when, skill, anchor, ready):
        return lambda sim: measured_now(sim) >= when - gold.lead_time(sim, skill, anchor) - 1e-9 and ready(sim)

    actions = []
    cancels_swing = False
    for when, skill, *rest in presses:
        anchor = rest[0] if rest else "hit"
        ready = gold._idle_or_cancelable(skill) if cancels_swing else gold.idle
        actions.append(WaitUntil(due(when, skill, anchor, ready), poll=0.01))
        actions.append(WaitUntil(usable(skill), poll=0.01, timeout=gold.PRESS_WAIT_LIMIT))
        actions.append(SkillAction(skill, interrupt=cancels_swing))
        cancels_swing = anchor == "cancel"
    return Rotation(actions)


def replay_scenario(scenario_id, display_name, presses, charge_axes):
    return Scenario(
        id=scenario_id,
        display_name=display_name,
        build=lambda: build_character(charge_axes),
        rotation=lambda: rotation(presses),
        setup=setup,
        duration=180,
        target=MEASURED_TARGET,
    )


SCENARIO = replay_scenario(
    "s4_twin_striker_crimson_350_raid",
    "Twin Striker (Crimson, S4・レイド武器350・3分間の実測の押し方)",
    PRESSES, BURNING_CHARGE_AXES,
)
